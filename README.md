# Project Handoff: Google Drive Activity Dashboard

## 1. What I'm building

I'm building a local Google Drive Activity Dashboard for Windows. It's a Python/FastAPI web dashboard that connects to my Google account through Google's OAuth flow and displays activity in Google Drive.

The app runs locally at:

`http://127.0.0.1:8765`

The project folder is:

`drive-activity-Dashboard`

The goal is to make it a polished, detailed personal activity dashboard for Google Drive, with historical activity, analytics, file histories, calendars, heatmaps, and search.

## 2. Current project status

The app successfully connects to Google Drive. I completed Google Cloud setup, enabled the Drive API and Drive Activity API, configured OAuth as an External app, added my Gmail account as a test user, and created a Desktop OAuth client.

The app initially had a Google OAuth `403 access_denied` error because my account wasn't added as a test user. That was resolved, and the app now works.

To start it on Windows PowerShell:

```powershell
cd "$HOME\Downloads\drive-activity-Dashboard"
python server.py
```

Then open `http://127.0.0.1:8765`.

The project uses Python, FastAPI, SQLite, Google OAuth, the Google Drive Activity API, the Google Drive Changes API, and a browser-based frontend.

## 3. Google APIs and permissions

The app currently uses these read-only OAuth scopes:

- `https://www.googleapis.com/auth/drive.activity.readonly`
- `https://www.googleapis.com/auth/drive.metadata.readonly`

It uses:
- **Drive Activity API** for historical activity events.
- **Drive Changes API** for ongoing change detection and syncing.

The app is intended to remain local and read-only. It should not modify, delete, or upload anything to Google Drive.

## 4. Existing functionality

The current version already has:

- Google OAuth connection.
- Local SQLite storage.
- Activity synchronization.
- Activity history retrieval.
- Timeline view.
- Overview dashboard.
- Activity metrics.
- Daily activity chart.
- Action breakdown chart.
- Clickable yearly heatmap.
- Previous-year and next-year navigation.
- Selected-day details.
- Monthly calendar.
- Timeline search.
- Action filters.
- Date filters.
- CSV export.
- API endpoints for status, connection, syncing, database information, summary, events, and CSV export.

The backend has these main endpoints:

- `/api/status`
- `/api/connect`
- `/api/start`
- `/api/disconnect`
- `/api/database`
- `/api/summary`
- `/api/events`
- `/api/export.csv`

The events endpoint currently supports limit, offset, action, search query, start date, and end date.

## 5. Files I provided

I uploaded a cleaned copy of the project source files. The individual files included:

- `server.py`
- `.gitignore`
- `README.md`
- `requirements.txt`
- `static/style.css`
- `static/index.html`

I also uploaded a cleaned `clone.zip` earlier.

The cleaned copy intentionally excludes:
- `credentials.json`
- `data/token.json`

The `.gitignore` excludes credentials, tokens, data, and local databases.

Important: Check whether `static/app.js` is present in the uploaded ZIP or project. It may not have been included among the individual files I uploaded.

## 6. What I want you to do

I want you to actually improve the existing project, not just give me a list of ideas.

Please inspect the source code and implement the upgrades below. Preserve the current working OAuth connection and existing functionality. Avoid rewriting the entire project unless necessary.

### A. Better analytics

Add useful activity analytics, including:

- Activity by weekday.
- Activity by hour of day, when timestamps support it.
- Activity by month.
- Activity by year.
- Year-over-year comparisons.
- Most active files.
- Most active folders, if the available data supports it.
- File-type distribution.
- Creation, editing, moving, deletion, and sharing trends.
- Sharing activity analytics.
- Custom date-range analytics.

Make the charts interactive where practical.

### B. Better search and filters

Expand the timeline filters to include:

- File name.
- Action type.
- Actor.
- Date range.
- File type.
- Folder, if available.

Make the filters work together rather than independently.

### C. Individual file history

I want to click a file and see its activity history.

Include:
- File name.
- File type.
- Relevant metadata.
- Chronological activity history.
- Actor information when available.
- Action details.
- Links to the file in Google Drive when a valid link is available.

Do not invent actor or action details that the API doesn't provide.

### D. Heatmap and calendar

The current version already has a clickable heatmap, year navigation, and selected-day event details. Improve these rather than replacing them.

Possible improvements:
- More useful hover information.
- Better activity intensity scaling.
- Clear selected-day styling.
- Faster year navigation.
- More detailed day-level activity.
- Better integration between the heatmap and timeline.
- Calendar navigation and filtering.

### E. Better syncing and reliability

Improve the sync system:

- Clear sync status.
- Last successful sync timestamp.
- Progress information.
- Manual sync button.
- Resumable historical imports.
- Pagination handling.
- Retry handling with exponential backoff.
- Duplicate prevention.
- Clear errors when authentication expires.
- Better disconnect behavior.
- Make sure background sync workers stop properly when disconnected.

Do not make syncing dependent on the browser tab staying open if it can reasonably be avoided.

### F. More accurate activity data

This is important.

Keep historical Activity API events distinct from Changes API detections.

Do not present every detected file change as a confirmed edit or user action. Label uncertain events clearly, such as "Change detected."

Preserve individual actions, actors, and targets when the API returns them. The API can group multiple actions, actors, or targets into one activity response, so avoid throwing away useful information.

Be careful with deletion events: a deleted or missing file may mean access was lost rather than that the file was physically deleted.

Google Docs, Sheets, and Slides revision history may not expose every edit or session. Do not promise keystroke-level or complete editing history.

If shared-drive support is practical, consider adding it.

### G. Privacy and security

Keep the app local-first.

- Bind the server to localhost only.
- Keep OAuth scopes read-only.
- Do not add external analytics or tracking.
- Do not send my Drive data to an AI service.
- Protect OAuth tokens and credentials.
- Consider Windows Credential Manager for token storage.
- Never include credentials or tokens in a distributed ZIP.
- Keep credentials and local data out of Git.

## 7. Important limitations to account for

The Google APIs do not guarantee complete lifetime history.

Historical activity availability is limited by what Google's API exposes. Drive Changes API is primarily for tracking changes going forward, not reconstructing every past action.

Google OAuth apps in Testing mode can have refresh-token expiration restrictions. With these Drive scopes, a refresh token may expire after seven days, requiring reauthentication.

The app should communicate these limitations honestly instead of claiming to track absolutely everything.

## 8. Suggested implementation order

Please work in this order:

1. Inspect the complete project and understand the existing architecture.
2. Fix any existing bugs without breaking the working OAuth flow.
3. Improve the backend data model so individual actions, actors, targets, and provenance are preserved.
4. Add the analytics endpoints and frontend charts.
5. Add advanced search and filters.
6. Add individual file history.
7. Improve syncing, progress, and disconnect behavior.
8. Improve the heatmap and calendar.
9. Improve the UI styling and usability.
10. Test the complete project from a clean setup.

## 9. What I expect as the deliverable

I want you to:

- Modify the actual source files.
- Return a complete, working ZIP of the upgraded project.
- Include all necessary Python and frontend files.
- Include an updated README with setup and run instructions.
- Include a requirements file.
- Keep `credentials.json`, OAuth tokens, and personal Drive data out of the ZIP.
- Tell me exactly how to replace my existing project and run the upgraded version.
- Test the app as much as your environment allows.
- Clearly state anything you could not test.

Do not just provide code snippets or describe what I should implement. I want the actual upgraded project files.

## 10. Current status — important honesty note

The previous assistant inspected the uploaded source and confirmed that the current app already has a clickable heatmap, year navigation, and selected-day details. It also identified the missing analytics and reliability features listed above.

However, **none of the requested upgrades have actually been implemented yet**, and no verified upgraded ZIP has been produced. The existing app still works in its current form, but it has not received the planned improvements.

Please start by inspecting the uploaded project files and then implement the upgrades directly.

---

# Google Drive Activity Dashboard

A local-only dashboard for importing the Google Drive Activity API history available to your account and then polling the Drive Changes API for new file changes.

**Read-only:** the app requests `drive.activity.readonly` and `drive.metadata.readonly`. It does not edit, move, share, or delete Drive files. Data and OAuth tokens are stored locally in `./data/`.

## What it can and cannot show

- Historical activity: imports every page returned by Drive Activity API for `items/root`.
- Ongoing change detection: polls the Drive Changes API while this app is running.
- Visualizations: overview counts, daily activity chart, GitHub-style heatmap, monthly calendar, searchable/filterable event timeline, and CSV export.
- The Activity API can report actions such as create, edit, move, rename, delete, restore, and permission changes.
- The Changes API reports changed file state, not a complete event narrative. The app labels those records as `Change detected`, `Trashed`, or `Removed from your Drive view` rather than guessing an exact action or actor.
- Google does not expose a guaranteed complete lifetime audit log for personal Drive accounts. Some old events, events on items you cannot access, and granular Docs revision/edit details may be unavailable. The dashboard imports all pages Google returns, not events Google does not expose.
- Continuous collection only runs while this local app is running. Keep the terminal window open.

## Requirements

- Python 3.10 or newer
- A Google account
- A Google Cloud project where **Google Drive API** and **Google Drive Activity API** are enabled

## Google Cloud setup

1. Open [Google Cloud Console](https://console.cloud.google.com/).
2. Create a project (or select an existing personal project).
3. In **APIs & Services → Library**, enable:
   - Google Drive API
   - Google Drive Activity API
4. In **Google Auth Platform / OAuth consent screen**, configure the app:
   - User type: External (for a personal Gmail account)
   - Add your own Google account as a test user while the app is in Testing.
   - The app is for personal/local use; do not publish it for other users without reviewing Google's verification requirements.
5. In **APIs & Services → Credentials**, create an OAuth client ID:
   - Application type: **Desktop app**
   - Download the JSON file.
6. Rename the downloaded file to `credentials.json` and put it in this project folder, beside `server.py`.

The requested scopes are restricted scopes under Google's current scope classification. For personal testing, Google's consent flow may still allow your own test account, potentially with an unverified-app warning. Do not share your client secret or `token.json`. If Google requires verification for your intended use, follow its current verification process.

Official references:
- [Drive Activity API requests and pagination](https://developers.google.com/workspace/drive/activity/v2/requests)
- [Drive Activity API query method](https://developers.google.com/workspace/drive/activity/v2/reference/rest/v2/activity/query)
- [Drive Changes API](https://developers.google.com/workspace/drive/api/guides/manage-changes)
- [OAuth for desktop applications](https://developers.google.com/identity/protocols/oauth2/native-app)
- [Google API OAuth scopes](https://developers.google.com/identity/protocols/oauth2/scopes)

## Install and run

### Windows PowerShell

```powershell
cd drive-activity-Dashboard
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python server.py
```

### macOS / Linux

```bash
cd drive-activity-Dashboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python server.py
```

Then open **http://127.0.0.1:8765** in your browser.

## First-time use

1. Click **Connect Google Drive**.
2. A Google authorization page opens. Choose your account and approve the read-only access.
3. Return to the dashboard.
4. Click **Import history & start tracking**.
5. Keep the server running. Initial history import may take time for a large account; progress is shown in the dashboard.
6. Use the date/action filters, timeline, calendar, heatmap, and CSV export.

The app snapshots a Drive Changes API page token before beginning the historical import. After the import, it processes changes since that snapshot to reduce the chance of missing activity that occurs during the import.

## Local data and privacy

- The server binds only to `127.0.0.1`, not your LAN.
- SQLite data is stored in `data/drive_activity.sqlite3`.
- OAuth credentials are stored in `data/token.json`.
- `credentials.json` is your OAuth client configuration and should remain private.
- The dashboard does not upload your activity database to a hosted service.
- Chart.js is loaded from jsDelivr for chart rendering; your Drive records are not sent to that CDN.
- Use **Disconnect & clear local token** to remove the saved OAuth token. Use **Delete local database** to erase imported activity records.

## Troubleshooting

- **`credentials.json` missing:** download the Desktop app OAuth JSON from Google Cloud Console and place it next to `server.py`.
- **API not enabled:** enable both Google Drive API and Google Drive Activity API in the selected Cloud project.
- **Access blocked / app not configured:** confirm your Google account is listed as a test user on the OAuth consent screen.
- **Insufficient permissions:** disconnect, remove `data/token.json`, restart, and connect again after confirming both scopes are configured.
- **Quota / rate limit:** wait and retry. The importer records the error in the status panel.
- **Port already in use:** change `PORT` near the bottom of `server.py`, then open the corresponding localhost URL.

This is a personal-use starter implementation, not a Google-certified product or a guaranteed archival audit system.
