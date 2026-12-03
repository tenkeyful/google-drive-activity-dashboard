from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DATA = BASE / "data"
DB_PATH = DATA / "drive_activity.sqlite3"
TOKEN_PATH = DATA / "token.json"
CLIENT_PATH = BASE / "credentials.json"

SCOPES = [
    "https://www.googleapis.com/auth/drive.activity.readonly",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]
POLL_SECONDS = 60
PAGE_SIZE = 100

app = FastAPI(title="Google Drive Activity Explorer")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

worker_lock = threading.Lock()
worker_thread: threading.Thread | None = None
connect_thread: threading.Thread | None = None
status_lock = threading.Lock()
status: dict[str, Any] = {
    "connected": False,
    "running": False,
    "phase": "idle",
    "message": "Connect your Google account to begin.",
    "historical_done": False,
    "history_pages": 0,
    "history_events": 0,
    "last_poll": None,
    "last_error": None,
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db():
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                event_time TEXT,
                action TEXT,
                actor TEXT,
                target TEXT,
                target_id TEXT,
                source TEXT,
                details TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_time ON events(event_time)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_action ON events(action)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        conn.commit()
        yield conn
    finally:
        conn.close()


def setting_get(key: str) -> str | None:
    with db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None


def setting_set(key: str, value: str) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        conn.commit()


def set_status(**updates: Any) -> None:
    with status_lock:
        status.update(updates)


def get_status() -> dict[str, Any]:
    with status_lock:
        result = dict(status)
    result["connected"] = TOKEN_PATH.exists()
    result["historical_done"] = setting_get("history_import_complete") == "1"
    result["last_poll"] = setting_get("last_poll")
    return result


def load_credentials() -> Credentials | None:
    if not TOKEN_PATH.exists():
        return None
    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            save_credentials(creds)
        return creds if creds.valid else None
    except Exception as exc:
        set_status(last_error=f"Could not load saved Google token: {exc}")
        return None


def save_credentials(creds: Credentials) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    try:
        os.chmod(TOKEN_PATH, 0o600)
    except OSError:
        pass


def services():
    creds = load_credentials()
    if not creds:
        raise HTTPException(status_code=401, detail="Google Drive is not connected.")
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    activity = build("driveactivity", "v2", credentials=creds, cache_discovery=False)
    return drive, activity


def stable_id(source: str, payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256((source + "|" + raw).encode("utf-8")).hexdigest()


def action_name(detail: Any) -> str:
    if not isinstance(detail, dict) or not detail:
        return "activity"
    key = next(iter(detail.keys()))
    labels = {
        "create": "Created",
        "edit": "Edited",
        "move": "Moved",
        "rename": "Renamed",
        "delete": "Deleted",
        "restore": "Restored",
        "permissionChange": "Permission changed",
        "comment": "Comment",
        "reference": "Referenced",
        "settingsChange": "Settings changed",
        "dlpChange": "Policy changed",
    }
    return labels.get(key, key.replace("_", " ").replace("-", " ").title())


def activity_actor(actors: Any) -> str:
    if not isinstance(actors, list) or not actors:
        return "Unknown actor"
    actor = actors[0] or {}
    user = actor.get("user", {}) if isinstance(actor, dict) else {}
    known = user.get("knownUser", {}) if isinstance(user, dict) else {}
    if known.get("isCurrentUser"):
        return "You"
    if known.get("personName"):
        return str(known["personName"]).split("/")[-1]
    deleted = user.get("deletedUser", {}) if isinstance(user, dict) else {}
    if deleted:
        return "Deleted user"
    if actor.get("administrator"):
        return "Administrator"
    if actor.get("system"):
        return "Google system"
    if actor.get("application"):
        return actor["application"].get("name", "Application")
    return "Unknown actor"


def activity_target(targets: Any) -> tuple[str, str]:
    if not isinstance(targets, list) or not targets:
        return "Drive item", ""
    target = targets[0] or {}
    item = target.get("driveItem", {}) if isinstance(target, dict) else {}
    resource_name = item.get("name", "")
    target_id = resource_name.split("/")[-1] if resource_name else ""
    title = item.get("title") or item.get("name") or "Drive item"
    return str(title), str(target_id)


def activity_time(activity: dict[str, Any]) -> str:
    if activity.get("timestamp"):
        return activity["timestamp"]
    time_range = activity.get("timeRange", {}) or {}
    return time_range.get("endTime") or time_range.get("startTime") or now_iso()


def save_event(event: dict[str, Any]) -> bool:
    event_id = event.get("id") or stable_id(event.get("source", "unknown"), event)
    with db() as conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO events
               (id,event_time,action,actor,target,target_id,source,details)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                event_id,
                event.get("event_time"),
                event.get("action", "Activity"),
                event.get("actor", "Unknown actor"),
                event.get("target", "Drive item"),
                event.get("target_id", ""),
                event.get("source", "activity"),
                json.dumps(event.get("details", {}), ensure_ascii=False, default=str),
            ),
        )
        conn.commit()
        return cur.rowcount > 0


def store_activity(activity: dict[str, Any]) -> int:
    detail = activity.get("primaryActionDetail") or {}
    if not detail and activity.get("actions"):
        first = activity["actions"][0] or {}
        detail = first.get("detail", {}) or {}
    target, target_id = activity_target(activity.get("targets"))
    event = {
        "source": "activity_api",
        "event_time": activity_time(activity),
        "action": action_name(detail),
        "actor": activity_actor(activity.get("actors")),
        "target": target,
        "target_id": target_id,
        "details": activity,
    }
    event["id"] = stable_id("activity_api", activity)
    return int(save_event(event))


def store_change(change: dict[str, Any]) -> int:
    file_obj = change.get("file") or {}
    file_id = change.get("fileId", "")
    removed = bool(change.get("removed"))
    if removed:
        label = "Removed from Drive view"
    elif file_obj.get("trashed"):
        label = "Trashed (current file state)"
    else:
        label = "Change detected"
    event_time = change.get("time") or file_obj.get("modifiedTime") or now_iso()
    event = {
        "source": "changes_api",
        "event_time": event_time,
        "action": label,
        "actor": "Not provided by Changes API",
        "target": file_obj.get("name") or (f"Drive item {file_id}" if file_id else "Drive item"),
        "target_id": file_id,
        "details": {
            "removed": removed,
            "trashed": file_obj.get("trashed"),
            "mimeType": file_obj.get("mimeType"),
            "modifiedTime": file_obj.get("modifiedTime"),
            "createdTime": file_obj.get("createdTime"),
            "webViewLink": file_obj.get("webViewLink"),
        },
    }
    event["id"] = stable_id("changes_api", {
        "fileId": file_id,
        "time": event_time,
        "removed": removed,
        "trashed": file_obj.get("trashed"),
        "modifiedTime": file_obj.get("modifiedTime"),
    })
    return int(save_event(event))


def get_start_token(drive) -> str:
    return drive.changes().getStartPageToken(
        supportsAllDrives=True
    ).execute()["startPageToken"]


def process_change_feed(drive, token: str) -> str:
    page_token = token
    while page_token:
        response = drive.changes().list(
            pageToken=page_token,
            spaces="drive",
            includeRemoved=True,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
            pageSize=100,
            fields=(
                "nextPageToken,newStartPageToken,"
                "changes(fileId,removed,time,file(id,name,mimeType,modifiedTime,"
                "createdTime,trashed,webViewLink,parents))"
            ),
        ).execute()
        for change in response.get("changes", []):
            store_change(change)
        if response.get("nextPageToken"):
            page_token = response["nextPageToken"]
        else:
            new_token = response.get("newStartPageToken")
            if new_token:
                setting_set("changes_page_token", new_token)
                return new_token
            return page_token
    return token


def historical_import(activity_service) -> None:
    set_status(phase="historical", message="Importing historical activity from Google…",
               history_pages=0, history_events=0, last_error=None)
    page_token = None
    pages = 0
    inserted = 0
    while True:
        body: dict[str, Any] = {
            "ancestorName": "items/root",
            "pageSize": PAGE_SIZE,
            "consolidationStrategy": {"none": {}},
        }
        if page_token:
            body["pageToken"] = page_token
        response = activity_service.activity().query(body=body).execute()
        pages += 1
        for activity in response.get("activities", []):
            inserted += store_activity(activity)
        page_token = response.get("nextPageToken")
        set_status(history_pages=pages, history_events=inserted,
                   message=f"Historical import: {pages} pages processed; {inserted} new events saved.")
        if not page_token:
            break
    setting_set("history_import_complete", "1")
    set_status(historical_done=True, message="Historical import complete. Starting live change tracking.")


def sync_worker() -> None:
    set_status(running=True, phase="starting", last_error=None)
    try:
        drive, activity_service = services()
        # Snapshot the changes cursor before history import so changes during import can be caught up.
        cursor = setting_get("changes_page_token")
        if not cursor:
            cursor = get_start_token(drive)
            setting_set("changes_page_token", cursor)

        if setting_get("history_import_complete") != "1":
            historical_import(activity_service)

        set_status(phase="catchup", message="Catching up with Drive changes since import began.")
        cursor = setting_get("changes_page_token") or cursor
        try:
            cursor = process_change_feed(drive, cursor)
        except HttpError as exc:
            # An invalid/expired cursor cannot be reconstructed; establish a fresh cursor and report the gap.
            if getattr(exc, "resp", None) is not None and exc.resp.status in (400, 410):
                cursor = get_start_token(drive)
                setting_set("changes_page_token", cursor)
                set_status(last_error="Google rejected the saved change cursor. A new cursor was created; changes during the gap may be missing.")
            else:
                raise

        set_status(phase="live", message="Live tracking is active. This continues while the local app is running.")
        while True:
            time.sleep(POLL_SECONDS)
            drive, _ = services()
            cursor = setting_get("changes_page_token") or cursor
            try:
                cursor = process_change_feed(drive, cursor)
                setting_set("last_poll", now_iso())
                set_status(phase="live", message="Live tracking is active.", last_error=None)
            except Exception as exc:
                set_status(last_error=f"Polling error: {exc}", message="Tracking will retry on the next interval.")
    except Exception as exc:
        set_status(phase="error", last_error=str(exc), message=f"Sync stopped: {exc}")
    finally:
        set_status(running=False)


def start_worker() -> bool:
    global worker_thread
    with worker_lock:
        if worker_thread and worker_thread.is_alive():
            return False
        worker_thread = threading.Thread(target=sync_worker, daemon=True, name="drive-sync")
        worker_thread.start()
        return True


def connect_worker() -> None:
    try:
        if not CLIENT_PATH.exists():
            raise FileNotFoundError(
                "credentials.json was not found. Follow the README Google Cloud setup and place it beside server.py."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_PATH), SCOPES)
        # The Desktop OAuth client uses Google's supported loopback redirect flow.
        creds = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=True,
            authorization_prompt_message="Opening Google authorization in your browser…",
            success_message="Google Drive connected. You can close this tab and return to the dashboard.",
        )
        save_credentials(creds)
        set_status(connected=True, phase="connected", message="Google Drive connected. Start the history import when ready.",
                   last_error=None)
    except Exception as exc:
        set_status(phase="error", last_error=str(exc), message=f"Connection failed: {exc}")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def api_status():
    return get_status()


@app.post("/api/connect")
def api_connect():
    global connect_thread
    if TOKEN_PATH.exists():
        return {"ok": True, "message": "A saved Google token already exists."}
    if not CLIENT_PATH.exists():
        raise HTTPException(status_code=400, detail="credentials.json is missing. See README.md.")
    if connect_thread and connect_thread.is_alive():
        return {"ok": True, "message": "Google authorization is already running."}
    connect_thread = threading.Thread(target=connect_worker, daemon=True, name="google-oauth")
    connect_thread.start()
    return {"ok": True, "message": "Authorization started. Complete the Google sign-in tab that opens."}


@app.post("/api/start")
def api_start():
    if not TOKEN_PATH.exists():
        raise HTTPException(status_code=401, detail="Connect Google Drive first.")
    started = start_worker()
    return {"ok": True, "started": started, "message": "Sync is already running." if not started else "Sync started."}


@app.post("/api/disconnect")
def api_disconnect():
    try:
        TOKEN_PATH.unlink(missing_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    set_status(connected=False, running=False, phase="idle",
               message="Local OAuth token removed. Imported activity data was kept.")
    return {"ok": True}


@app.delete("/api/database")
def api_delete_database():
    with db() as conn:
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM settings")
        conn.commit()
    return {"ok": True}


@app.get("/api/summary")
def api_summary():
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) n FROM events").fetchone()["n"]
        actions = conn.execute(
            "SELECT action,COUNT(*) n FROM events GROUP BY action ORDER BY n DESC"
        ).fetchall()
        sources = conn.execute(
            "SELECT source,COUNT(*) n FROM events GROUP BY source"
        ).fetchall()
        daily = conn.execute(
            """SELECT substr(event_time,1,10) day,COUNT(*) n
               FROM events WHERE event_time IS NOT NULL
               GROUP BY day ORDER BY day"""
        ).fetchall()
        unique_files = conn.execute(
            "SELECT COUNT(DISTINCT target_id) n FROM events WHERE target_id != ''"
        ).fetchone()["n"]
        latest = conn.execute(
            "SELECT MAX(event_time) t FROM events"
        ).fetchone()["t"]
    return {
        "total": total,
        "unique_files": unique_files,
        "actions": [{"action": r["action"], "count": r["n"]} for r in actions],
        "sources": [{"source": r["source"], "count": r["n"]} for r in sources],
        "daily": [{"day": r["day"], "count": r["n"]} for r in daily],
        "latest": latest,
    }


@app.get("/api/events")
def api_events(
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    action: str | None = None,
    q: str | None = None,
    start: str | None = None,
    end: str | None = None,
):
    clauses, params = [], []
    if action and action != "All actions":
        clauses.append("action = ?")
        params.append(action)
    if q:
        clauses.append("(target LIKE ? OR actor LIKE ? OR action LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if start:
        clauses.append("event_time >= ?")
        params.append(start)
    if end:
        clauses.append("event_time < ?")
        params.append(end)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) n FROM events" + where, params).fetchone()["n"]
        rows = conn.execute(
            "SELECT id,event_time,action,actor,target,target_id,source,details "
            "FROM events" + where + " ORDER BY event_time DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
    return {
        "total": total,
        "events": [dict(r) for r in rows],
    }


@app.get("/api/export.csv")
def api_export():
    import csv
    import io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["timestamp", "action", "actor", "target", "target_id", "source", "details"])
    with db() as conn:
        rows = conn.execute(
            "SELECT event_time,action,actor,target,target_id,source,details "
            "FROM events ORDER BY event_time DESC"
        ).fetchall()
    for row in rows:
        writer.writerow(list(row))
    data = output.getvalue().encode("utf-8-sig")
    return StreamingResponse(
        iter([data]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="drive-activity-export.csv"'},
    )


if __name__ == "__main__":
    import uvicorn
    DATA.mkdir(parents=True, exist_ok=True)
    print("Google Drive Activity Explorer: http://127.0.0.1:8765")
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info")
