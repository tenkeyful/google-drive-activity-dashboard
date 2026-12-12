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

from fastapi import FastAPI, HTTPException, Query, Request as FastAPIRequest
from fastapi.responses import FileResponse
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
stop_event = threading.Event()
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
        conn.execute("PRAGMA foreign_keys=ON")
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
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(events)")}
        if "account_email" not in columns:
            conn.execute("ALTER TABLE events ADD COLUMN account_email TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_time ON events(event_time)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_account_time ON events(account_email,event_time)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_action ON events(action)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        conn.execute("""CREATE TABLE IF NOT EXISTS event_actions (
            event_id TEXT NOT NULL, ordinal INTEGER NOT NULL, action TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(event_id, ordinal),
            FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS event_actors (
            event_id TEXT NOT NULL, ordinal INTEGER NOT NULL, actor TEXT NOT NULL,
            actor_type TEXT, raw TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY(event_id, ordinal), FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS event_targets (
            event_id TEXT NOT NULL, ordinal INTEGER NOT NULL, target TEXT NOT NULL,
            target_id TEXT, mime_type TEXT, raw TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY(event_id, ordinal), FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_event_targets_id ON event_targets(target_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_event_actors_actor ON event_actors(actor)")
        marker = conn.execute("SELECT value FROM settings WHERE key='normalized_schema_v1'").fetchone()
        if not marker:
            for row in conn.execute("SELECT id,source,details FROM events").fetchall():
                try:
                    payload = json.loads(row["details"] or "{}")
                except (TypeError, json.JSONDecodeError):
                    payload = {}
                if row["source"] == "activity_api" and isinstance(payload, dict):
                    raw_actions = payload.get("actions", []) or []
                    for i, action in enumerate(raw_actions):
                        if isinstance(action, dict):
                            conn.execute("INSERT OR IGNORE INTO event_actions VALUES(?,?,?,?)",
                                (row["id"], i, action_name(action.get("detail", {})),
                                 json.dumps(action.get("detail", {}), ensure_ascii=False)))
                    if not raw_actions and payload.get("primaryActionDetail"):
                        detail = payload["primaryActionDetail"]
                        conn.execute("INSERT OR IGNORE INTO event_actions VALUES(?,?,?,?)",
                            (row["id"], 0, action_name(detail), json.dumps(detail, ensure_ascii=False)))
                    for i, actor in enumerate(actor_records(payload.get("actors"))):
                        conn.execute("INSERT OR IGNORE INTO event_actors VALUES(?,?,?,?,?)",
                            (row["id"], i, actor["name"], actor["type"],
                             json.dumps(actor["raw"], ensure_ascii=False)))
                    for i, target in enumerate(target_records(payload.get("targets"))):
                        conn.execute("INSERT OR IGNORE INTO event_targets VALUES(?,?,?,?,?,?)",
                            (row["id"], i, target["name"], target["id"], target["mime_type"],
                             json.dumps(target["raw"], ensure_ascii=False)))
                else:
                    conn.execute("INSERT OR IGNORE INTO event_actions VALUES(?,?,?,?)",
                        (row["id"], 0, row["action"], "{}"))
                    conn.execute("INSERT OR IGNORE INTO event_actors VALUES(?,?,?,?,?)",
                        (row["id"], 0, row["actor"], "unknown", "{}"))
                    if row["target_id"]:
                        conn.execute("INSERT OR IGNORE INTO event_targets VALUES(?,?,?,?,?,?)",
                            (row["id"], 0, row["target"], row["target_id"], None, "{}"))
            conn.execute("INSERT INTO settings(key,value) VALUES('normalized_schema_v1','1')")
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
        account = conn.execute("SELECT value FROM settings WHERE key='active_account_email'").fetchone()
        account_email = account["value"] if account else None
        cur = conn.execute(
            """INSERT OR IGNORE INTO events
               (id,event_time,action,actor,target,target_id,source,details,account_email)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (event_id, event.get("event_time"), event.get("action", "Activity"),
             event.get("actor", "Unknown actor"), event.get("target", "Drive item"),
             event.get("target_id", ""), event.get("source", "activity"),
             json.dumps(event.get("details", {}), ensure_ascii=False, default=str), account_email))
        inserted = cur.rowcount > 0
        if inserted:
            for i, item in enumerate(event.get("actions", [])):
                conn.execute("INSERT OR IGNORE INTO event_actions VALUES(?,?,?,?)",
                    (event_id, i, item.get("action", "Activity"),
                     json.dumps(item.get("detail", {}), ensure_ascii=False, default=str)))
            for i, item in enumerate(event.get("actors", [])):
                conn.execute("INSERT OR IGNORE INTO event_actors VALUES(?,?,?,?,?)",
                    (event_id, i, item.get("name", "Unknown actor"), item.get("type"),
                     json.dumps(item.get("raw", {}), ensure_ascii=False, default=str)))
            for i, item in enumerate(event.get("targets", [])):
                conn.execute("INSERT OR IGNORE INTO event_targets VALUES(?,?,?,?,?,?)",
                    (event_id, i, item.get("name", "Drive item"), item.get("id"),
                     item.get("mime_type"), json.dumps(item.get("raw", {}), ensure_ascii=False, default=str)))
        conn.commit()
        return inserted


def actor_records(actors: Any) -> list[dict[str, Any]]:
    records = []
    for actor in actors if isinstance(actors, list) else []:
        actor = actor if isinstance(actor, dict) else {}
        user = actor.get("user", {})
        known = user.get("knownUser", {}) if isinstance(user, dict) else {}
        if known.get("isCurrentUser"): name, typ = "You", "user"
        elif known.get("personName"): name, typ = str(known["personName"]).split("/")[-1], "user"
        elif user.get("deletedUser"): name, typ = "Deleted user", "deleted_user"
        elif actor.get("administrator"): name, typ = "Administrator", "administrator"
        elif actor.get("system"): name, typ = "Google system", "system"
        elif actor.get("application"): name, typ = actor["application"].get("name", "Application"), "application"
        else: name, typ = "Unknown actor", "unknown"
        records.append({"name": name, "type": typ, "raw": actor})
    return records


def target_records(targets: Any) -> list[dict[str, Any]]:
    records = []
    for target in targets if isinstance(targets, list) else []:
        target = target or {}
        item = target.get("driveItem", {}) if isinstance(target, dict) else {}
        resource = item.get("name", "")
        records.append({"name": item.get("title") or resource or "Drive item",
                        "id": resource.split("/")[-1] if resource else "",
                        "mime_type": item.get("mimeType"), "raw": target})
    return records


def store_activity(activity: dict[str, Any]) -> int:
    raw_actions = activity.get("actions", []) or []
    action_records = [{"action": action_name(a.get("detail", {})), "detail": a.get("detail", {})}
                      for a in raw_actions if isinstance(a, dict)]
    primary = activity.get("primaryActionDetail") or (raw_actions[0].get("detail", {}) if raw_actions else {})
    if not action_records and primary:
        action_records = [{"action": action_name(primary), "detail": primary}]
    actors = actor_records(activity.get("actors"))
    targets = target_records(activity.get("targets"))
    event = {
        "source": "activity_api", "event_time": activity_time(activity),
        "action": action_name(primary),
        "actor": ", ".join(dict.fromkeys(a["name"] for a in actors)) or "Unknown actor",
        "target": targets[0]["name"] if targets else "Drive item",
        "target_id": targets[0]["id"] if targets else "",
        "actions": action_records, "actors": actors, "targets": targets,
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
        "targets": [{"name": file_obj.get("name") or "Drive item", "id": file_id,
                     "mime_type": file_obj.get("mimeType"), "raw": file_obj}],
        "actors": [{"name": "Not provided by Changes API", "type": "unknown", "raw": {}}],
        "actions": [{"action": label, "detail": {}}],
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
    while page_token and not stop_event.is_set():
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
    while not stop_event.is_set():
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
    if stop_event.is_set():
        set_status(phase="idle", message="Historical import paused by disconnect.")
        return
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
        if stop_event.is_set():
            return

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
        while not stop_event.wait(POLL_SECONDS):
            if not TOKEN_PATH.exists():
                break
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
        if stop_event.is_set():
            set_status(phase="idle", message="Tracking stopped.")


def start_worker() -> bool:
    global worker_thread
    with worker_lock:
        if worker_thread and worker_thread.is_alive():
            return False
        stop_event.clear()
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
            prompt="select_account",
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


@app.get("/api/account")
def api_account():
    """Return the connected Google profile using the existing Drive metadata scope."""
    drive, _activity = services()
    try:
        about = drive.about().get(fields="user(displayName,emailAddress,photoLink)").execute()
        user = about.get("user", {})
        email = user.get("emailAddress") or ""
        if email:
            with db() as conn:
                conn.execute("UPDATE events SET account_email=? WHERE account_email IS NULL", (email,))
                conn.execute("INSERT INTO settings(key,value) VALUES('active_account_email',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (email,))
                conn.commit()
        return {
            "connected": bool(user),
            "name": user.get("displayName") or email or "Google account",
            "email": email,
            "photo": user.get("photoLink") or "",
        }
    except HttpError as exc:
        raise HTTPException(status_code=502, detail=f"Could not load Google account profile: {exc}")


@app.post("/api/connect")
async def api_connect(request: FastAPIRequest):
    global connect_thread
    payload = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    switch_account = bool(payload.get("switch_account")) if isinstance(payload, dict) else False
    if TOKEN_PATH.exists() and not switch_account:
        return {"ok": True, "message": "A Google account is already connected."}
    if not CLIENT_PATH.exists():
        raise HTTPException(status_code=400, detail="credentials.json is missing. See README.md.")
    if connect_thread and connect_thread.is_alive():
        return {"ok": True, "message": "Google authorization is already running."}
    if switch_account:
        stop_event.set()
        try:
            TOKEN_PATH.unlink(missing_ok=True)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not clear the previous account token: {exc}")
        # Sync cursors belong to the old Google account. Keep its collected events,
        # but force a fresh historical import and Changes API cursor for the new account.
        with db() as conn:
            conn.execute("DELETE FROM settings WHERE key IN ('history_import_complete','changes_page_token','last_poll')")
            conn.commit()
        set_status(connected=False, running=False, phase="idle", historical_done=False,
                   message="Previous Google account disconnected. Choose another account in the browser.")
    connect_thread = threading.Thread(target=connect_worker, daemon=True, name="google-oauth")
    connect_thread.start()
    return {"ok": True, "message": "Google authorization started. Choose the Google account to connect in the browser."}


@app.post("/api/start")
def api_start():
    if not TOKEN_PATH.exists():
        raise HTTPException(status_code=401, detail="Connect Google Drive first.")
    started = start_worker()
    return {"ok": True, "started": started, "message": "Sync is already running." if not started else "Sync started."}


@app.post("/api/disconnect")
def api_disconnect():
    stop_event.set()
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
        active = conn.execute("SELECT value FROM settings WHERE key='active_account_email'").fetchone()
        account_email = active["value"] if active else None
        scope = " WHERE account_email=?" if account_email else ""
        args = (account_email,) if account_email else ()
        total = conn.execute("SELECT COUNT(*) n FROM events" + scope, args).fetchone()["n"]
        actions = conn.execute(
            "SELECT a.action,COUNT(*) n FROM event_actions a JOIN events e ON e.id=a.event_id" +
            (" WHERE e.account_email=?" if account_email else "") + " GROUP BY a.action ORDER BY n DESC", args
        ).fetchall()
        sources = conn.execute(
            "SELECT source,COUNT(*) n FROM events" + scope + " GROUP BY source", args
        ).fetchall()
        daily = conn.execute(
            """SELECT substr(event_time,1,10) day,COUNT(*) n
               FROM events WHERE event_time IS NOT NULL""" +
            (" AND account_email=?" if account_email else "") + " GROUP BY day ORDER BY day", args
        ).fetchall()
        unique_files = conn.execute(
            "SELECT COUNT(DISTINCT target_id) n FROM events WHERE target_id != ''" +
            (" AND account_email=?" if account_email else ""), args
        ).fetchone()["n"]
        latest = conn.execute(
            "SELECT MAX(event_time) t FROM events" + scope, args
        ).fetchone()["t"]
    active_days = [(r["day"], int(r["n"])) for r in daily]
    best_day = max(active_days, key=lambda item: item[1]) if active_days else (None, 0)
    day_keys = {day for day, count in active_days if count > 0}
    longest = current = run = 0
    previous = run_start = longest_start = longest_end = None
    from datetime import date, timedelta
    for day in sorted(day_keys):
        d = date.fromisoformat(day)
        if previous and d == previous + timedelta(days=1):
            run += 1
        else:
            run, run_start = 1, d
        if run > longest:
            longest, longest_start, longest_end = run, run_start, d
        previous = d
    if day_keys:
        today = datetime.now(timezone.utc).date()
        cursor = today if today.isoformat() in day_keys else today - timedelta(days=1)
        current_end = cursor if cursor.isoformat() in day_keys else None
        while cursor.isoformat() in day_keys:
            current += 1
            cursor -= timedelta(days=1)
        current_start = cursor + timedelta(days=1) if current else None
        first = date.fromisoformat(min(day_keys)); last = date.fromisoformat(max(day_keys))
        span = max(1, (last - first).days + 1)
        average = total / span
    else:
        current_start = current_end = None
        average = 0
    return {
        "contributions": {"total": total, "best_day": best_day[1], "best_day_date": best_day[0],
                          "average": round(average, 2), "longest_streak": longest, "current_streak": current,
                          "longest_start": longest_start.isoformat() if longest_start else None,
                          "longest_end": longest_end.isoformat() if longest_end else None,
                          "current_start": current_start.isoformat() if current_start else None,
                          "current_end": current_end.isoformat() if current_end else None},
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
    source: str | None = None,
    mime_type: str | None = None,
    actor: str | None = None,
    hour: int | None = None,
):
    clauses, params = [], []
    active = setting_get("active_account_email")
    if active:
        clauses.append("account_email=?"); params.append(active)
    if action and action != "All actions":
        clauses.append("(action = ? OR EXISTS (SELECT 1 FROM event_actions a WHERE a.event_id=events.id AND a.action = ?))")
        params.extend([action, action])
    if q:
        clauses.append("""(target LIKE ? OR actor LIKE ? OR action LIKE ? OR details LIKE ?
            OR EXISTS (SELECT 1 FROM event_actions a WHERE a.event_id=events.id AND a.action LIKE ?)
            OR EXISTS (SELECT 1 FROM event_targets t WHERE t.event_id=events.id AND t.target LIKE ?)
            OR EXISTS (SELECT 1 FROM event_actors a WHERE a.event_id=events.id AND a.actor LIKE ?))""")
        like = f"%{q}%"
        params.extend([like, like, like, like, like, like, like])
    if source and source != "all":
        clauses.append("source = ?")
        params.append(source)
    if mime_type:
        clauses.append("EXISTS (SELECT 1 FROM event_targets t WHERE t.event_id=events.id AND t.mime_type LIKE ?)")
        params.append(f"%{mime_type}%")
    if actor:
        clauses.append("EXISTS (SELECT 1 FROM event_actors a WHERE a.event_id=events.id AND a.actor LIKE ?)")
        params.append(f"%{actor}%")
    if start:
        clauses.append("event_time >= ?")
        params.append(start)
    if end:
        clauses.append("event_time < ?")
        params.append(end)
    if hour is not None:
        if hour < 0 or hour > 23:
            raise HTTPException(status_code=422, detail="hour must be between 0 and 23")
        clauses.append("CAST(substr(event_time,12,2) AS INTEGER) = ?")
        params.append(hour)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) n FROM events" + where, params).fetchone()["n"]
        rows = conn.execute(
            "SELECT id,event_time,action,actor,target,target_id,source,details "
            "FROM events" + where + " ORDER BY event_time DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
        enriched = []
        for row in rows:
            item = dict(row)
            event_id = item["id"]
            item["actions"] = [dict(x) for x in conn.execute(
                "SELECT ordinal,action,detail FROM event_actions WHERE event_id=? ORDER BY ordinal", (event_id,))]
            item["actors"] = [dict(x) for x in conn.execute(
                "SELECT ordinal,actor,actor_type FROM event_actors WHERE event_id=? ORDER BY ordinal", (event_id,))]
            item["targets"] = [dict(x) for x in conn.execute(
                "SELECT ordinal,target,target_id,mime_type FROM event_targets WHERE event_id=? ORDER BY ordinal", (event_id,))]
            enriched.append(item)
    return {"total": total, "events": enriched}


@app.get("/api/analytics")
def api_analytics(start: str | None = None, end: str | None = None):
    clauses, params = [], []
    active = setting_get("active_account_email")
    if active: clauses.append("events.account_email=?"); params.append(active)
    if start: clauses.append("event_time >= ?"); params.append(start)
    if end: clauses.append("event_time < ?"); params.append(end)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as conn:
        actor_where = where.replace("event_time", "events.event_time")
        by_actor = conn.execute("""SELECT a.actor,COUNT(DISTINCT a.event_id) count
            FROM event_actors a JOIN events ON events.id=a.event_id""" + actor_where +
            " GROUP BY a.actor ORDER BY count DESC LIMIT 15", params).fetchall()
        by_hour = conn.execute("SELECT CAST(substr(event_time,12,2) AS INTEGER) hour,COUNT(*) count FROM events" +
                               where + " GROUP BY hour ORDER BY hour", params).fetchall()
        by_source = conn.execute("SELECT source,COUNT(*) count FROM events" + where +
                                 " GROUP BY source ORDER BY count DESC", params).fetchall()
        by_mime = conn.execute("""SELECT COALESCE(NULLIF(mime_type,''),'Unknown') mime_type,COUNT(DISTINCT event_id) count
            FROM event_targets JOIN events ON events.id=event_targets.event_id""" +
            where.replace("event_time", "events.event_time") + " GROUP BY mime_type ORDER BY count DESC LIMIT 12", params).fetchall()
    return {"actors":[dict(r) for r in by_actor], "hours":[dict(r) for r in by_hour],
            "sources":[dict(r) for r in by_source], "mime_types":[dict(r) for r in by_mime]}


@app.get("/api/drive/tree")
def api_drive_tree():
    drive, _activity = services()
    files, token = [], None
    try:
        while True:
            result = drive.files().list(
                q="trashed=false", pageSize=1000, pageToken=token,
                orderBy="folder,name", spaces="drive",
                fields="nextPageToken,files(id,name,mimeType,parents,modifiedTime,webViewLink,size)"
            ).execute()
            files.extend(result.get("files", []))
            token = result.get("nextPageToken")
            if not token: break
        return {"files": files}
    except HttpError as exc:
        raise HTTPException(status_code=502, detail=f"Could not list Drive items: {exc}")


@app.get("/api/files/{file_id}/history")
def api_file_history(file_id: str):
    active = setting_get("active_account_email")
    account_clause = " AND e.account_email=?" if active else ""
    params = [file_id, file_id, file_id, file_id] + ([active] if active else [])
    with db() as conn:
        rows = conn.execute("""SELECT DISTINCT e.id,e.event_time,e.action,e.actor,
            COALESCE(t.target,e.target) AS target,? AS target_id,e.source,e.details
            FROM events e LEFT JOIN event_targets t ON t.event_id=e.id AND t.target_id=?
            WHERE (e.target_id=? OR t.target_id=?)""" + account_clause + " ORDER BY e.event_time DESC",
            params).fetchall()
        enriched = []
        for row in rows:
            item = dict(row)
            item["actions"] = [dict(x) for x in conn.execute(
                "SELECT ordinal,action,detail FROM event_actions WHERE event_id=? ORDER BY ordinal", (item["id"],))]
            item["actors"] = [dict(x) for x in conn.execute(
                "SELECT ordinal,actor,actor_type FROM event_actors WHERE event_id=? ORDER BY ordinal", (item["id"],))]
            enriched.append(item)
    return {"file_id": file_id, "total": len(rows), "events": enriched}



if __name__ == "__main__":
    import uvicorn
    DATA.mkdir(parents=True, exist_ok=True)
    print("Google Drive Activity Explorer: http://127.0.0.1:8765")
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info")


