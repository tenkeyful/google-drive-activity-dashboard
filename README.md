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
