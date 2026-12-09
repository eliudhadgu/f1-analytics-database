# F1 Fan Analytics Database

A relational Formula 1 database with a local HTML dashboard for Checkpoint 3.

## Run the dashboard

From the repository root, with Python 3.9 or newer:

```sh
python3 Checkpoint3/server.py
```

Open **http://127.0.0.1:8000** in your browser. No packages, build step, or internet access are required. Stop the server with Ctrl+C. Open the served URL; opening `index.html` directly cannot access the Python API.

The first run copies `Checkpoint2/Checkpoint2-dbase.sqlite3` into `Checkpoint3/data/f1.sqlite3`. All dashboard changes persist in that ignored working copy. The original Checkpoint 2 database and SQL script remain unchanged. To reset the dashboard, stop the server, remove the working copy, then restart.

For another port or working database location:

```sh
python3 Checkpoint3/server.py --port 8080 --database /tmp/f1-local.sqlite3
```

`--database` uses an existing compatible database or creates a copy of the Checkpoint 2 database at that path. Startup adds the summary view and sponsor tracking table to the selected working database. This is a loopback-only classroom application, without production authentication or hosting configuration.

Each tab loads its data into a table when opened. Dropdowns above each table query the database immediately when changed. Season selections are independent for rankings, teammates, and season summaries. Sponsor writes happen only when you click Add, Update industry, or Delete.

## Walkthrough

1. **Points rankings:** Use the season dropdown to select 2024 or 2023. Rankings aggregate recorded race points with `RANK()`, preserving tied ranks. Drivers without results are excluded. The 2025 season demonstrates an empty result.
2. **Teammate comparison:** Use the season and teammate-pair dropdowns to choose a comparison. See races ahead and the individual shared results. The SQL self-joins `Result` on both race ID and team ID, so only shared races and the recorded race-day team count. A non-null finish beats an unclassified result; both unclassified and equal classified finishes are reported separately.
3. **Circuit explorer:** Use the driver dropdown to see their best classified finish at every circuit across all seasons in the database. A CTE and `ROW_NUMBER()` select one result per circuit, breaking ties by race date, then race ID.
4. **Season summary:** Use the driver and season dropdowns to query the summary. This queries the persistent `Checkpoint2_Driver_Season_Summary` database view for starts, points, and wins. `CASE` assigns a performance category. Results appear as a table of starts, points, wins, and category.
5. **Sponsors:** Enter `New Sponsor` with industry `Technology` and click **Add sponsor**. Its new table row appears first. Change the new industry field to `Analytics` and select **Update industry**, then **Delete**. The activity log reports each single-row operation. The backend allows changes only to sponsors added through this interface; existing records are read-only in this UI. Activity history lasts for the current page session, while sponsor changes persist in SQLite.

The database includes four races each in 2023 and 2024 and none in 2025.

## Files and verification

- `Checkpoint3/server.py`: local HTTP server, parameterized SQLite queries, view initialization, and sponsor CRUD API.
- `Checkpoint3/static/`: responsive HTML, CSS, and JavaScript; no external assets or libraries.
- `Checkpoint3/test_server.py`: integration tests against isolated temporary database copies.

Run database tests and JavaScript syntax validation:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s Checkpoint3 -v
node --check Checkpoint3/static/app.js
```
