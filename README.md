# Google Drive Activity Dashboard

A local-only dashboard for importing the Google Drive Activity API history available to your account and then polling the Drive Changes API for new file changes.

The interface uses a blue, green, and yellow visual palette with the operating system default sans-serif font.

**Read-only:** the app requests `drive.activity.readonly` and `drive.metadata.readonly`. It does not edit, move, share, or delete Drive files. Data and OAuth tokens are stored locally in `./data/`.

## What it can and cannot show

- Historical activity: imports every page returned by Drive Activity API for `items/root`.
- Ongoing change detection: polls the Drive Changes API while this app is running.
- Visualizations: overview metrics, daily activity chart, action breakdown, actor/file-type analytics, an interactive 24-hour UTC activity log, a 2D/3D-style annual heatmap, a year-selectable activity calendar, and a searchable/filterable event timeline.
- Normalized event provenance: each event retains every reported action, actor, and target in dedicated SQLite child tables, in addition to the untouched source payload.
- File-level history: open a file from the timeline to inspect all locally recorded events associated with its Drive file ID.
- Advanced timeline filters: text search across event details and normalized records, action, source, MIME type, and date range.
- Sync lifecycle: visible import status, resumable history import, account switching, connected-account profile display (name, email, and available profile photo), and disconnect that signals the background worker to stop without deleting imported data.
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
6. Use the date/action filters, timeline, activity calendar, heatmap views, and analytics dial.

The app snapshots a Drive Changes API page token before beginning the historical import. After the import, it processes changes since that snapshot to reduce the chance of missing activity that occurs during the import. Existing databases are upgraded in place: normalized action/actor/target rows are backfilled from the raw Activity API payload where available.

## Local data and privacy

- The server binds only to `127.0.0.1`, not your LAN.
- SQLite data is stored in `data/drive_activity.sqlite3`.
- OAuth credentials are stored in `data/token.json`.
- `credentials.json` is your OAuth client configuration and should remain private.
- The dashboard does not upload your activity database to a hosted service.
- Chart.js is loaded from jsDelivr for chart rendering; your Drive records are not sent to that CDN.
- Use **Disconnect** to stop live tracking and remove the saved OAuth token; imported activity remains.
- Use **Change Google account** in the header to authorize a different Google account. Account-specific sync cursors are reset so the new account gets its own historical import. Previously collected records remain in the same local database, so activity from multiple accounts will appear together; keep this in mind if you switch between personal and work accounts.
- To erase imported records, delete `data/drive_activity.sqlite3` while the app is stopped.

## Troubleshooting

- **`credentials.json` missing:** download the Desktop app OAuth JSON from Google Cloud Console and place it next to `server.py`.
- **API not enabled:** enable both Google Drive API and Google Drive Activity API in the selected Cloud project.
- **Access blocked / app not configured:** confirm your Google account is listed as a test user on the OAuth consent screen.
- **Insufficient permissions:** disconnect, remove `data/token.json`, restart, and connect again after confirming both scopes are configured.
- **Quota / rate limit:** wait and retry. The importer records the error in the status panel.
- **Port already in use:** change `PORT` near the bottom of `server.py`, then open the corresponding localhost URL.

This is a personal-use starter implementation, not a Google-certified product or a guaranteed archival audit system.



## Data model and API additions

The `events` table remains the canonical event index. The `event_actions`, `event_actors`, and `event_targets` tables preserve one row per reported action, actor, and target, including order and raw object JSON. Each row is linked to its event ID. The original Google Activity API object remains in `events.details` as provenance.

Additional local endpoints:
- `GET /api/analytics` — actor, hour-of-day (UTC), source, and MIME-type breakdowns.
- `GET /api/files/{file_id}/history` — event history for one Drive file ID.
- `GET /api/events` accepts `source`, `mime_type`, `actor`, and UTC `hour` filters in addition to text, action, and date filters.
- Activity detail cards render readable action, actor, target, and MIME-type summaries instead of dumping the raw Activity API JSON payload.

## Tests

Run the local unit tests with:

```bash
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
```

The tests use synthetic API payloads and do not contact Google or require OAuth credentials.


## Replace an existing installation

1. Stop the old dashboard process (`Ctrl+C` in the terminal).
2. Make a backup of the existing `data/` directory if you want to keep your imported activity database.
3. Rename the old project folder (for example, `drive-activity-dashboard-old`) rather than extracting over a running installation.
4. Extract this ZIP into a new folder named `drive-activity-dashboard`.
5. Copy your own Google OAuth Desktop client JSON into that folder and name it `credentials.json`. This file is intentionally not included in the ZIP.
6. If retaining previous imports, copy your backed-up `data/` directory into the new project folder. The first database access runs the normalized-table migration automatically.
7. Follow the install and run commands above. Open `http://127.0.0.1:8765`.

On Windows PowerShell, from the extracted project folder:

```powershell
py -3 -m venv .venv
.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python server.py
```

On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python server.py
```

To run the synthetic regression tests, install `requirements-dev.txt` and run `python -m pytest -q`.

## Verification scope

The included regression tests cover multi-action/actor/target persistence, file-history lookup, MIME/source filtering, and analytics queries using synthetic payloads. Python compilation and JavaScript syntax checks were also run. Live Google OAuth, Google API quota behavior, and a real account's historical import/change feed were not exercised in this build environment; those require your own Google Cloud OAuth client and account.



## Updated dashboard behavior

- Activity records are tagged with the connected Google account email and the dashboard summary, analytics, timeline, heatmap, and file-history views are scoped to that account. Previously imported records are retained when switching accounts.
- On the first profile load after upgrading, legacy records without an account tag are attributed to the account currently connected. If the old shared database already contained imports from multiple Google accounts, the earlier records cannot be reliably separated because the original schema did not store account identity; back up the database before upgrading if you need to preserve it for manual reconciliation.
- The Drive explorer has been removed from the dashboard because its folder navigation was not reliable.
- The heatmap includes contribution totals, best day, average events per day, longest streak, and current streak. Streaks are consecutive UTC calendar days with at least one recorded event; the current streak may include yesterday when there is no event yet today.
- The 3D terrain uses a light palette matching the 2D heatmap. The combined view stacks 3D above 2D.


## Latest interface refinements

- The 24-hour circular dial is replaced by a centered, selectable hourly activity log. Selecting an hour filters the timeline; selecting a heatmap day loads that day's recorded events.
- Actor filtering is a dropdown populated from locally stored most-active actor data; actor rows can also be selected directly.
- The contribution summary is labeled Events and appears at the upper-right of the 3D heatmap, with Average directly below; Streaks appears at the lower-left. Both cards use equal dimensions.
- 2D and 3D heatmap levels use the same monochrome blue palette.
- Latest event timestamp is shown inside the metric carousel.
- The Drive explorer was removed from the interface.
