# F1 Fan Analytics Database

A relational Formula 1 database with a local web dashboard. It holds real data for the 2014–2026 seasons.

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
 
A search box above the tabs finds drivers, teams and circuits as you type. Each result has buttons that jump to the matching tab with the right driver, team or circuit already selected.
 
1. **Season results:** Use the season dropdown to select a season. *Driver standings* aggregates recorded race points with `RANK()`, preserving tied ranks, and shows starts and wins. Sprint points are included in each driver's total. Switch to *Race by race* to pick one Grand Prix and see its full finishing order, with grid position and places gained or lost. A *Corrected* badge marks a result edited in the Admin tab. A season with no races, such as 2013, demonstrates an empty result.
2. **Teammate comparison:** Use the season and teammate-pair dropdowns to choose a comparison. See races ahead and the individual shared results. The SQL self-joins `Result` on both race ID and team ID, so only shared races and the recorded race-day team count. A non-null finish beats an unclassified result; both unclassified and equal classified finishes are reported separately.
3. **Circuit explorer:** *A driver's best circuits* shows their best classified finish at every circuit across all seasons in the database. A CTE and `ROW_NUMBER()` select one result per circuit, breaking ties by race date, then race ID. *Best drivers at a circuit* lists every driver who has raced there, ordered by wins, then podiums, then points.
4. **Season summary:** Use the driver and season dropdowns to query the summary. This queries the persistent `Checkpoint2_Driver_Season_Summary` database view for starts, points, and wins. `CASE` assigns a performance category. Results appear as a table of starts, points, wins, and category.
5. **Team profile:** Use the team dropdown to see a team's season-by-season points, wins and podiums next to its engine supplier from `Uses_Engine`. An *Engine switch* badge marks the first season with a new supplier, so results before and after can be compared. The page also lists the team's drivers (from `Drives_For`) and sponsors (from `Sponsored_By`).
6. **Admin:** Choose an area with the buttons at the top. Writes persist in SQLite and the activity log reports each single-row operation.
   - **Correct results:** Pick a season and race, change a driver's finish, points or status, and click **Save**. Click **Restore original** to put the imported values back.
   - **Drivers, Teams, Races:** Fill in the form and click **Add**. The new row appears in the table below, where you can edit its fields and click **Save**, or click **Delete**.
   - **Sponsors:** Enter `New Sponsor` with industry `Technology`, choose a team and a start date, and click **Add sponsor** (INSERT). Its new table row appears first. Change the industry to `Analytics` and select **Save** (UPDATE), then **Delete** (DELETE).
 
   The backend allows edits and deletes only for records created through this interface; imported records are read-only. Deleting a record that something depends on, such as a team that still has a sponsor linked to it, shows a message instead of failing.

## Data
 
- **Drivers, teams, circuits, races and results** come from [F1DB](https://github.com/f1db/f1db) (release asset `f1db-sqlite.zip`), loaded into the Checkpoint 2 schema for 2014–2026.
- **Sponsors and sponsorship dates** are curated by hand, because F1DB has no sponsorship data. They cover main and title sponsors only (8 sponsors, 9 team links). Sources are listed in comments in `build_database.py`.
- `Result.points` is `DECIMAL(5,2)` instead of `INTEGER`, because some races award half points.
 
To regenerate `f1-source.sqlite3`, unzip `f1db-sqlite.zip` and run:
 
```sh
python3 Checkpoint3/tools/build_database.py --f1db path/to/f1db.db --out f1.sqlite3
```

## Files and verification

- `Checkpoint3/server.py`: local HTTP server, parameterized SQLite queries, view initialization, and sponsor CRUD API.
- `Checkpoint3/static/`: responsive HTML, CSS, and JavaScript; no external assets or libraries.
- `Checkpoint3/f1-source.sqlite3`: the populated database (never modified by the app).
- `Checkpoint3/test_server.py`: integration tests against isolated temporary database copies.

Run database tests and JavaScript syntax validation:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s Checkpoint3 -v
node --check Checkpoint3/static/app.js
```
