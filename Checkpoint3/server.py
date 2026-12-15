"""Local F1 dashboard: Python standard library + SQLite, no dependencies."""
import argparse
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'f1-source.sqlite3'  # pristine 2014-2026 database; copied to data/ on first run
DEFAULT_DB = ROOT / 'data' / 'f1.sqlite3'
VIEW_SQL = '''CREATE VIEW IF NOT EXISTS Checkpoint2_Driver_Season_Summary AS
SELECT s.season_year, d.driver_id, d.first_name, d.last_name,
       COUNT(*) AS recorded_starts, SUM(res.points) AS total_points,
       SUM(CASE WHEN res.finish_position = 1 THEN 1 ELSE 0 END) AS wins
FROM Result res JOIN Driver d ON d.driver_id = res.driver_id
JOIN Race r ON r.race_id = res.race_id JOIN Season s ON s.season_id = r.season_id
GROUP BY s.season_id, s.season_year, d.driver_id, d.first_name, d.last_name'''

# Allowed values for Result.status; 'Finished' is the only status with a finish position.
RESULT_STATUSES = ('Finished', 'Retired', 'Disqualified', 'Not classified', 'Did not start')


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with sqlite3.connect('file:' + str(SOURCE) + '?mode=ro', uri=True) as src:
            with sqlite3.connect(path) as dst:
                src.backup(dst)
    with connect(path) as db:
        db.execute(VIEW_SQL)
        db.execute('''CREATE TABLE IF NOT EXISTS Interface_Demo_Sponsor (
            sponsor_id INTEGER PRIMARY KEY REFERENCES Sponsor(sponsor_id) ON DELETE CASCADE)''')
        # Which drivers, teams and races were created through the interface (only these may be edited or deleted).
        db.execute('''CREATE TABLE IF NOT EXISTS Interface_Created (
            entity TEXT NOT NULL CHECK (entity IN ('driver', 'team', 'race')),
            entity_id INTEGER NOT NULL,
            PRIMARY KEY (entity, entity_id))''')


def rows(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]


def original_results(race_id):
    """Original (finish, points, status) per driver for one race, read from the
    pristine f1-source.sqlite3 so corrections can be flagged and restored."""
    if not SOURCE.exists():
        return {}
    with closing(sqlite3.connect(SOURCE.as_uri() + '?mode=ro', uri=True)) as src:
        return {driver: (finish, float(points), status) for driver, finish, points, status in src.execute(
            'SELECT driver_id, finish_position, points, status FROM Result WHERE race_id=?', (race_id,))}


def save_result(db, race_id, driver_id, finish, points, status):
    """Validate and apply one correction to a Result row (used by edit and restore).

    Rules: status must be known; points 0-60 in steps of 0.5; a finish position is
    a whole number within the race's field and only allowed with status 'Finished';
    no two drivers may hold the same finish position in one race."""
    if not db.execute('SELECT 1 FROM Result WHERE race_id=? AND driver_id=?', (race_id, driver_id)).fetchone():
        raise LookupError('Result not found.')
    if status not in RESULT_STATUSES:
        raise ValueError('Status must be one of: ' + ', '.join(RESULT_STATUSES) + '.')
    if isinstance(points, bool) or not isinstance(points, (int, float)) or not 0 <= points <= 60 or (points * 2) % 1:
        raise ValueError('Points must be a number from 0 to 60 in steps of 0.5.')
    if finish is not None:
        field_size = db.execute('SELECT COUNT(*) FROM Result WHERE race_id=?', (race_id,)).fetchone()[0]
        if isinstance(finish, bool) or not isinstance(finish, int) or not 1 <= finish <= field_size:
            raise ValueError(f'Finish position must be a whole number from 1 to {field_size} for this race.')
    if status == 'Finished' and finish is None:
        raise ValueError('A finished result needs a finish position.')
    if status != 'Finished' and finish is not None:
        raise ValueError('Only a Finished result can have a finish position. Clear it or change the status.')
    if finish is not None:
        holder = db.execute('''SELECT d.first_name || ' ' || d.last_name FROM Result res
            JOIN Driver d ON d.driver_id=res.driver_id
            WHERE res.race_id=? AND res.finish_position=? AND res.driver_id<>?''',
            (race_id, finish, driver_id)).fetchone()
        if holder:
            raise ValueError(f'P{finish} is already held by {holder[0]}. Correct that result first.')
    db.execute('UPDATE Result SET finish_position=?, points=?, status=? WHERE race_id=? AND driver_id=?',
               (finish, points, status, race_id, driver_id))


def read_data(db, route, params):
    def integer(key):
        try:
            return int(params[key][0])
        except (KeyError, ValueError, IndexError):
            raise ValueError('Choose a valid ' + key.replace('_', ' ') + '.')
    def text(key, limit=50):
        value = params.get(key, [''])[0].strip()
        if len(value) > limit:
            raise ValueError(f'Search text must be at most {limit} characters.')
        # Strip accents so "Pérez" finds "Perez" (names are stored without accents).
        return ''.join(c for c in unicodedata.normalize('NFKD', value) if not unicodedata.combining(c))
    if route in ('/api/admin/drivers', '/api/admin/teams', '/api/admin/races'):
        spec = RECORDS[route.rsplit('/', 1)[1]]
        imported = db.execute(f"SELECT COUNT(*) FROM {spec['table']} WHERE {spec['key']} NOT IN "
                              f"(SELECT entity_id FROM Interface_Created WHERE entity=?)", (spec['entity'],)).fetchone()[0]
        if spec['entity'] == 'race':
            records = rows(db, '''SELECT r.race_id, r.race_name, r.round_number, r.race_date, r.circuit_id,
                s.season_year, c.circuit_name FROM Race r JOIN Season s ON s.season_id=r.season_id
                JOIN Circuit c ON c.circuit_id=r.circuit_id
                WHERE r.race_id IN (SELECT entity_id FROM Interface_Created WHERE entity='race')
                ORDER BY r.race_id DESC''')
        else:
            records = rows(db, f"SELECT * FROM {spec['table']} WHERE {spec['key']} IN "
                               f"(SELECT entity_id FROM Interface_Created WHERE entity=?) ORDER BY {spec['key']} DESC",
                           (spec['entity'],))
        return {'records': records, 'imported': imported}
    if route == '/api/options':
        return {'seasons': rows(db, '''SELECT s.season_year, COUNT(r.race_id) AS races
            FROM Season s LEFT JOIN Race r ON r.season_id=s.season_id
            GROUP BY s.season_id ORDER BY s.season_year DESC'''),
                'pairs': rows(db, '''SELECT DISTINCT s.season_year, t.team_id, t.team_name,
                    a.driver_id AS first_id, b.driver_id AS second_id,
                    d1.first_name || ' ' || d1.last_name AS first_driver,
                    d2.first_name || ' ' || d2.last_name AS second_driver
                    FROM Result a JOIN Result b ON a.race_id=b.race_id
                        AND a.team_id=b.team_id AND a.driver_id<b.driver_id
                    JOIN Race r ON r.race_id=a.race_id JOIN Season s ON s.season_id=r.season_id
                    JOIN Team t ON t.team_id=a.team_id
                    JOIN Driver d1 ON d1.driver_id=a.driver_id
                    JOIN Driver d2 ON d2.driver_id=b.driver_id
                    ORDER BY s.season_year, t.team_name, a.driver_id, b.driver_id'''),
                'drivers': rows(db, '''SELECT driver_id, first_name || ' ' || last_name AS name
                    FROM Driver ORDER BY last_name, first_name'''),
                'teams': rows(db, 'SELECT team_id, team_name FROM Team ORDER BY team_name'),
                'circuits': rows(db, 'SELECT circuit_id, circuit_name, country FROM Circuit ORDER BY circuit_name')}
    if route == '/api/rankings':
        return rows(db, '''SELECT RANK() OVER (ORDER BY SUM(res.points) DESC) AS rank,
            d.driver_id, d.first_name || ' ' || d.last_name AS driver,
            COUNT(*) AS starts, SUM(res.points) AS points,
            SUM(CASE WHEN res.finish_position=1 THEN 1 ELSE 0 END) AS wins
            FROM Result res JOIN Driver d ON d.driver_id=res.driver_id
            JOIN Race r ON r.race_id=res.race_id JOIN Season s ON s.season_id=r.season_id
            WHERE s.season_year=? GROUP BY d.driver_id ORDER BY points DESC, d.driver_id''',
            (integer('season'),))
    if route in ('/api/teammates', '/api/shared-races'):
        season = integer('season')
        # Only results in the SAME race and SAME race-day team form a comparison.
        base = '''FROM Result a JOIN Result b ON a.race_id=b.race_id
            AND a.team_id=b.team_id AND a.driver_id<b.driver_id
            JOIN Driver d1 ON d1.driver_id=a.driver_id JOIN Driver d2 ON d2.driver_id=b.driver_id
            JOIN Team t ON t.team_id=a.team_id JOIN Race r ON r.race_id=a.race_id
            JOIN Season s ON s.season_id=r.season_id WHERE s.season_year=?'''
        if route == '/api/shared-races':
            return rows(db, '''SELECT r.race_name, r.race_date, a.finish_position AS first_finish,
                b.finish_position AS second_finish, a.points AS first_points, b.points AS second_points '''
                + base + ' AND a.driver_id=? AND b.driver_id=? AND a.team_id=? ORDER BY r.race_date, r.race_id',
                (season, integer('first'), integer('second'), integer('team')))
        return rows(db, '''SELECT t.team_id, t.team_name, a.driver_id AS first_id, b.driver_id AS second_id,
            d1.first_name || ' ' || d1.last_name AS first_driver,
            d2.first_name || ' ' || d2.last_name AS second_driver, COUNT(*) AS shared_races,
            SUM(CASE WHEN a.finish_position IS NOT NULL AND
                (b.finish_position IS NULL OR a.finish_position<b.finish_position) THEN 1 ELSE 0 END) AS first_ahead,
            SUM(CASE WHEN b.finish_position IS NOT NULL AND
                (a.finish_position IS NULL OR b.finish_position<a.finish_position) THEN 1 ELSE 0 END) AS second_ahead,
            SUM(CASE WHEN a.finish_position IS NULL AND b.finish_position IS NULL THEN 1 ELSE 0 END) AS both_retired,
            SUM(CASE WHEN a.finish_position=b.finish_position THEN 1 ELSE 0 END) AS ties ''' + base +
            ' GROUP BY t.team_id, a.driver_id, b.driver_id ORDER BY t.team_name, a.driver_id, b.driver_id', (season,))
    if route == '/api/circuits':
        return rows(db, '''WITH ranked AS (
            SELECT r.*, res.finish_position, res.points,
            ROW_NUMBER() OVER (PARTITION BY r.circuit_id
                ORDER BY res.finish_position, r.race_date, r.race_id) AS rn
            FROM Result res JOIN Race r ON r.race_id=res.race_id
            WHERE res.driver_id=? AND res.finish_position IS NOT NULL)
            SELECT c.circuit_name, c.country, ranked.finish_position AS best_finish,
                ranked.race_name, ranked.race_date, ranked.points
            FROM ranked JOIN Circuit c ON c.circuit_id=ranked.circuit_id
            WHERE rn=1 ORDER BY best_finish, c.circuit_name''', (integer('driver'),))
    if route == '/api/summary':
        return rows(db, '''SELECT *, CASE WHEN wins>0 THEN 'Race winner'
            WHEN total_points>0 THEN 'Points scorer without a win' ELSE 'No points' END AS category
            FROM Checkpoint2_Driver_Season_Summary WHERE driver_id=? AND season_year=?''',
            (integer('driver'), integer('season')))
    if route == '/api/sponsors':
        # 'teams' lists each team the sponsor backs, e.g. 'McLaren (2020–2022); Williams (2023–present)'.
        return rows(db, '''SELECT s.*, CASE WHEN d.sponsor_id IS NULL THEN 0 ELSE 1 END AS is_demo,
            (SELECT group_concat(link, '; ') FROM (
                SELECT t.team_name || ' (' || substr(sb.start_date, 1, 4) || '–' ||
                       COALESCE(substr(sb.end_date, 1, 4), 'present') || ')' AS link
                FROM Sponsored_By sb JOIN Team t ON t.team_id = sb.team_id
                WHERE sb.sponsor_id = s.sponsor_id ORDER BY sb.start_date)) AS teams
            ,(SELECT team_id FROM Sponsored_By WHERE sponsor_id=s.sponsor_id ORDER BY start_date LIMIT 1) AS link_team_id,
            (SELECT start_date FROM Sponsored_By WHERE sponsor_id=s.sponsor_id ORDER BY start_date LIMIT 1) AS link_start,
            (SELECT end_date FROM Sponsored_By WHERE sponsor_id=s.sponsor_id ORDER BY start_date LIMIT 1) AS link_end
            FROM Sponsor s LEFT JOIN Interface_Demo_Sponsor d ON d.sponsor_id=s.sponsor_id
            ORDER BY is_demo DESC, s.sponsor_id''')
    if route == '/api/races':
        return rows(db, '''SELECT r.race_id, r.round_number, r.race_name, r.race_date
            FROM Race r JOIN Season s ON s.season_id=r.season_id
            WHERE s.season_year=? ORDER BY r.race_date, r.race_id''', (integer('season'),))
    if route == '/api/race-results':
        race = integer('race')
        original = original_results(race)
        data = rows(db, '''SELECT res.race_id, res.driver_id, d.first_name || ' ' || d.last_name AS driver,
            t.team_name, res.grid_position, res.finish_position, res.points, res.status
            FROM Result res JOIN Driver d ON d.driver_id=res.driver_id JOIN Team t ON t.team_id=res.team_id
            WHERE res.race_id=? ORDER BY res.finish_position IS NULL, res.finish_position, d.driver_id''', (race,))
        for row in data:  # flag rows that differ from the original data
            row['modified'] = original.get(row['driver_id']) not in (
                None, (row['finish_position'], float(row['points']), row['status']))
        return data
    if route == '/api/team-profile':
        team = integer('team')
        info = db.execute('SELECT team_id, team_name, home_country FROM Team WHERE team_id=?', (team,)).fetchone()
        if not info:
            raise LookupError('Team not found.')
        # One row per season the team raced. The engine supplier comes from Uses_Engine:
        # any deal whose date range overlaps that calendar year.
        seasons = rows(db, '''SELECT s.season_year, COUNT(DISTINCT res.race_id) AS races,
                SUM(res.points) AS points,
                SUM(CASE WHEN res.finish_position = 1 THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN res.finish_position <= 3 THEN 1 ELSE 0 END) AS podiums,
                (SELECT group_concat(es.supplier_name, ' / ') FROM Uses_Engine u
                    JOIN Engine_Supplier es ON es.supplier_id = u.supplier_id
                    WHERE u.team_id = res.team_id AND u.start_date <= s.season_year || '-12-31'
                      AND (u.end_date IS NULL OR u.end_date >= s.season_year || '-01-01')) AS engine
            FROM Result res JOIN Race r ON r.race_id = res.race_id JOIN Season s ON s.season_id = r.season_id
            WHERE res.team_id = ? GROUP BY s.season_id ORDER BY s.season_year''', (team,))
        drivers = rows(db, '''SELECT d.driver_id, d.first_name || ' ' || d.last_name AS driver, f.car_number,
                f.start_date, f.end_date FROM Drives_For f JOIN Driver d ON d.driver_id = f.driver_id
            WHERE f.team_id = ? ORDER BY f.start_date, d.last_name''', (team,))
        sponsors = rows(db, '''SELECT sp.sponsor_name, sp.industry, sb.start_date, sb.end_date
            FROM Sponsored_By sb JOIN Sponsor sp ON sp.sponsor_id = sb.sponsor_id
            WHERE sb.team_id = ? ORDER BY sb.start_date, sp.sponsor_name''', (team,))
        return {'team': dict(info), 'seasons': seasons, 'drivers': drivers, 'sponsors': sponsors}
    if route == '/api/circuit-drivers':
        # Every driver who raced at this circuit, best performers first.
        return rows(db, '''SELECT d.driver_id, d.first_name || ' ' || d.last_name AS driver,
            COUNT(*) AS starts,
            SUM(CASE WHEN res.finish_position = 1 THEN 1 ELSE 0 END) AS wins,
            SUM(CASE WHEN res.finish_position <= 3 THEN 1 ELSE 0 END) AS podiums,
            MIN(res.finish_position) AS best_finish, SUM(res.points) AS points
            FROM Result res JOIN Race r ON r.race_id = res.race_id
            JOIN Driver d ON d.driver_id = res.driver_id
            WHERE r.circuit_id = ?
            GROUP BY d.driver_id
            ORDER BY wins DESC, podiums DESC, points DESC, d.last_name, d.first_name''', (integer('circuit'),))
    if route == '/api/search':
        query = text('q')
        if len(query) < 2:
            return {'drivers': [], 'teams': [], 'circuits': []}
        # '!' is the LIKE escape character, so a typed %, _ or ! matches literally.
        escaped = query.replace('!', '!!').replace('%', '!%').replace('_', '!_')
        anywhere, prefix = '%' + escaped + '%', escaped + '%'
        drivers = rows(db, '''SELECT d.driver_id, d.first_name || ' ' || d.last_name AS name, d.nationality,
                (SELECT MIN(s.season_year) FROM Result res JOIN Race r ON r.race_id = res.race_id
                    JOIN Season s ON s.season_id = r.season_id WHERE res.driver_id = d.driver_id) AS first_year,
                (SELECT MAX(s.season_year) FROM Result res JOIN Race r ON r.race_id = res.race_id
                    JOIN Season s ON s.season_id = r.season_id WHERE res.driver_id = d.driver_id) AS last_year
            FROM Driver d
            WHERE d.first_name || ' ' || d.last_name LIKE ? ESCAPE '!'
               OR d.last_name || ' ' || d.first_name LIKE ? ESCAPE '!'
            ORDER BY CASE WHEN d.last_name LIKE ? ESCAPE '!' OR d.first_name LIKE ? ESCAPE '!' THEN 0 ELSE 1 END,
                d.last_name, d.first_name LIMIT 8''', (anywhere, anywhere, prefix, prefix))
        teams = rows(db, '''SELECT t.team_id, t.team_name, t.home_country,
                (SELECT MIN(s.season_year) FROM Result res JOIN Race r ON r.race_id = res.race_id
                    JOIN Season s ON s.season_id = r.season_id WHERE res.team_id = t.team_id) AS first_year,
                (SELECT MAX(s.season_year) FROM Result res JOIN Race r ON r.race_id = res.race_id
                    JOIN Season s ON s.season_id = r.season_id WHERE res.team_id = t.team_id) AS last_year
            FROM Team t WHERE t.team_name LIKE ? ESCAPE '!'
            ORDER BY CASE WHEN t.team_name LIKE ? ESCAPE '!' THEN 0 ELSE 1 END, t.team_name LIMIT 8''',
                     (anywhere, prefix))
        circuits = rows(db, '''SELECT c.circuit_id, c.circuit_name, c.country FROM Circuit c
            WHERE c.circuit_name LIKE ? ESCAPE '!' OR c.country LIKE ? ESCAPE '!'
            ORDER BY CASE WHEN c.circuit_name LIKE ? ESCAPE '!' THEN 0 ELSE 1 END, c.circuit_name LIMIT 8''',
                        (anywhere, anywhere, prefix))
        return {'drivers': drivers, 'teams': teams, 'circuits': circuits}
    raise LookupError('Endpoint not found.')


def required_text(body, key, limit, label=None):
    value = body.get(key)
    label = label or key.replace('_', ' ').capitalize()
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f'{label} must be 1–{limit} characters.')
    return value.strip()


def optional_text(body, key, limit):
    value = body.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(f'{key.replace("_", " ").capitalize()} must be at most {limit} characters.')
    return value.strip()


def iso_date(value, label):
    # Return a YYYY-MM-DD string for a real calendar date, or raise a friendly error.
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value.strip()):
        raise ValueError(f'{label} must be a date like 2024-03-02.')
    try:
        date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(f'{label} is not a real calendar date.')
    return value.strip()


def whole_number(value, label, low, high):
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{label} must be a whole number from {low} to {high}.')
    return value


def driver_values(db, body, own_id):
    first, last = required_text(body, 'first_name', 50), required_text(body, 'last_name', 50)
    nationality = optional_text(body, 'nationality', 50)
    born = body.get('date_of_birth')
    born = iso_date(born, 'Date of birth') if born not in (None, '') else None
    if born and not '1850-01-01' <= born <= date.today().isoformat():
        raise ValueError('Date of birth must be between 1850 and today.')
    if db.execute('''SELECT 1 FROM Driver WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?)
                     AND COALESCE(date_of_birth,'')=COALESCE(?,'') AND driver_id IS NOT ?''',
                  (first, last, born, own_id)).fetchone():
        raise ValueError(f'A driver named {first} {last} with that birth date already exists.')
    return (first, last, nationality, born)


def team_values(db, body, own_id):
    name = required_text(body, 'team_name', 100)
    if db.execute('SELECT 1 FROM Team WHERE lower(team_name)=lower(?) AND team_id IS NOT ?', (name, own_id)).fetchone():
        raise ValueError(f'A team named {name} already exists.')
    return (name, optional_text(body, 'home_country', 50))


def race_values(db, body, own_id):
    name = required_text(body, 'race_name', 100)
    year = whole_number(body.get('season_year'), 'Season', 1950, 2100)
    season = db.execute('SELECT season_id FROM Season WHERE season_year=?', (year,)).fetchone()
    if not season:
        raise ValueError(f'Season {year} is not in the database. Choose one of the listed seasons.')
    round_number = whole_number(body.get('round_number'), 'Round', 1, 30)
    race_date = iso_date(body.get('race_date'), 'Race date')
    if int(race_date[:4]) != year:
        raise ValueError(f'Race date must fall in {year}.')
    circuit = whole_number(body.get('circuit_id'), 'Circuit', 1, 10**9)
    if not db.execute('SELECT 1 FROM Circuit WHERE circuit_id=?', (circuit,)).fetchone():
        raise ValueError('Choose a valid circuit.')
    if db.execute('SELECT 1 FROM Race WHERE season_id=? AND round_number=? AND race_id IS NOT ?',
                  (season[0], round_number, own_id)).fetchone():
        raise ValueError(f'Round {round_number} already exists in {year}.')
    return (name, round_number, race_date, circuit, season[0])


# What the Admin tab may add, edit and delete. 'blockers' count rows that would make a delete unsafe.
RECORDS = {
    'drivers': dict(table='Driver', key='driver_id', entity='driver', parse=driver_values,
                    columns=('first_name', 'last_name', 'nationality', 'date_of_birth'),
                    blockers=(('race results', 'SELECT COUNT(*) FROM Result WHERE driver_id=?'),
                              ('team assignments', 'SELECT COUNT(*) FROM Drives_For WHERE driver_id=?'))),
    'teams': dict(table='Team', key='team_id', entity='team', parse=team_values,
                  columns=('team_name', 'home_country'),
                  blockers=(('race results', 'SELECT COUNT(*) FROM Result WHERE team_id=?'),
                            ('driver assignments', 'SELECT COUNT(*) FROM Drives_For WHERE team_id=?'),
                            ('sponsor links', 'SELECT COUNT(*) FROM Sponsored_By WHERE team_id=?'),
                            ('engine records', 'SELECT COUNT(*) FROM Uses_Engine WHERE team_id=?'))),
    'races': dict(table='Race', key='race_id', entity='race', parse=race_values,
                  columns=('race_name', 'round_number', 'race_date', 'circuit_id', 'season_id'),
                  blockers=(('race results', 'SELECT COUNT(*) FROM Result WHERE race_id=?'),)),
}


def sponsor_link(db, body):
    # Parse an optional team link from a sponsor request: None = not mentioned, False = no team,
    # otherwise (team, start, end).
    if 'team_id' not in body:
        return None
    if body['team_id'] in (None, ''):
        return False
    team = whole_number(body['team_id'], 'Team', 1, 10**9)
    if not db.execute('SELECT 1 FROM Team WHERE team_id=?', (team,)).fetchone():
        raise ValueError('Choose a valid team.')
    start = iso_date(body.get('start_date'), 'Start date')
    end = body.get('end_date')
    end = iso_date(end, 'End date') if end not in (None, '') else None
    if end and end < start:
        raise ValueError('End date cannot be before the start date.')
    return (team, start, end)


def save_sponsor_link(db, sponsor_id, link):
    if link is None:
        return
    db.execute('DELETE FROM Sponsored_By WHERE sponsor_id=?', (sponsor_id,))
    if link:
        db.execute('INSERT INTO Sponsored_By(sponsor_id, team_id, start_date, end_date) VALUES (?,?,?,?)',
                   (sponsor_id, *link))


def record_id(route):
    try:
        return int(route.rsplit('/', 1)[1])
    except ValueError:
        raise ValueError('Invalid record ID.')


def mutate(db, method, route, body):
    field = lambda key, limit: required_text(body, key, limit)
    if route == '/api/sponsors' and method == 'POST':
        name, industry, link = field('sponsor_name', 100), field('industry', 50), sponsor_link(db, body)
        cursor = db.execute('INSERT INTO Sponsor(sponsor_name,industry) VALUES (?,?)', (name, industry))
        db.execute('INSERT INTO Interface_Demo_Sponsor VALUES (?)', (cursor.lastrowid,))
        save_sponsor_link(db, cursor.lastrowid, link)
        return {'message': 'Sponsor added.', 'sponsor_id': cursor.lastrowid, 'changes': 1}
    if route.startswith('/api/sponsors/') and method in ('PATCH', 'DELETE'):
        sponsor_id = record_id(route)
        if not db.execute('SELECT 1 FROM Interface_Demo_Sponsor WHERE sponsor_id=?', (sponsor_id,)).fetchone():
            raise ValueError('Only sponsors created by this interface can be changed or deleted.')
        if method == 'PATCH':
            link = sponsor_link(db, body)
            if not any(k in body for k in ('sponsor_name', 'industry', 'team_id')):
                raise ValueError('Nothing to update.')
            if 'sponsor_name' in body:
                db.execute('UPDATE Sponsor SET sponsor_name=? WHERE sponsor_id=?', (field('sponsor_name', 100), sponsor_id))
            if 'industry' in body:
                db.execute('UPDATE Sponsor SET industry=? WHERE sponsor_id=?', (field('industry', 50), sponsor_id))
            save_sponsor_link(db, sponsor_id, link)
            return {'message': 'Sponsor updated.', 'changes': 1}
        db.execute('DELETE FROM Sponsored_By WHERE sponsor_id=?', (sponsor_id,))
        db.execute('DELETE FROM Sponsor WHERE sponsor_id=?', (sponsor_id,))
        return {'message': 'Sponsor deleted.', 'changes': 1}
    kind = route.split('/')[2] if route.startswith('/api/') and len(route.split('/')) > 2 else ''
    spec = RECORDS.get(kind)
    if spec and route == f'/api/{kind}' and method == 'POST':
        values = spec['parse'](db, body, None)
        marks = ','.join('?' * len(values))
        cursor = db.execute(f"INSERT INTO {spec['table']}({','.join(spec['columns'])}) VALUES ({marks})", values)
        db.execute('INSERT INTO Interface_Created VALUES (?,?)', (spec['entity'], cursor.lastrowid))
        return {'message': f"{spec['entity'].capitalize()} added.", 'id': cursor.lastrowid, 'changes': 1}
    if spec and route.startswith(f'/api/{kind}/') and method in ('PATCH', 'DELETE'):
        rid = record_id(route)
        if not db.execute('SELECT 1 FROM Interface_Created WHERE entity=? AND entity_id=?', (spec['entity'], rid)).fetchone():
            raise ValueError(f"Only {kind} created by this interface can be changed or deleted.")
        if method == 'PATCH':
            values = spec['parse'](db, body, rid)
            sets = ','.join(f'{c}=?' for c in spec['columns'])
            db.execute(f"UPDATE {spec['table']} SET {sets} WHERE {spec['key']}=?", (*values, rid))
            return {'message': f"{spec['entity'].capitalize()} updated.", 'changes': 1}
        for what, sql in spec['blockers']:
            count = db.execute(sql, (rid,)).fetchone()[0]
            if count:
                raise ValueError(f"This {spec['entity']} has {count} {what} and can't be deleted. Remove those first.")
        db.execute(f"DELETE FROM {spec['table']} WHERE {spec['key']}=?", (rid,))
        db.execute('DELETE FROM Interface_Created WHERE entity=? AND entity_id=?', (spec['entity'], rid))
        return {'message': f"{spec['entity'].capitalize()} deleted.", 'changes': 1}
    if route.startswith('/api/results/') and method in ('PATCH', 'POST'):
        parts = route.split('/')[3:]  # [race_id, driver_id] or [race_id, driver_id, 'restore']
        try:
            race_id, driver_id = int(parts[0]), int(parts[1])
        except (ValueError, IndexError):
            raise ValueError('Invalid result ID.')
        if method == 'PATCH' and len(parts) == 2:
            save_result(db, race_id, driver_id, body.get('finish_position'), body.get('points'), body.get('status'))
            return {'message': 'Result corrected.', 'changes': 1}
        if method == 'POST' and parts[2:] == ['restore']:
            original = original_results(race_id).get(driver_id)
            if not original:
                raise ValueError('No original result is available to restore.')
            save_result(db, race_id, driver_id, *original)
            return {'message': 'Original result restored.', 'changes': 1}
    raise LookupError('Endpoint not found.')


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, db_path, **kwargs):
        self.db_path = db_path
        super().__init__(*args, directory=str(ROOT / 'static'), **kwargs)

    def respond(self, code, value):
        payload = json.dumps(value).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def api(self):
        try:
            url = urlsplit(self.path)
            with connect(self.db_path) as db:
                if self.command == 'GET':
                    result = read_data(db, url.path, parse_qs(url.query))
                else:
                    origin = self.headers.get('Origin')
                    if origin and origin != 'http://' + self.headers.get('Host', ''):
                        self.respond(403, {'error': 'Cross-origin changes are not allowed.'})
                        return
                    if self.headers.get_content_type() != 'application/json':
                        raise ValueError('Send application/json.')
                    length = int(self.headers.get('Content-Length', '0'))
                    if length < 0 or length > 4096:
                        raise ValueError('Request body is too large.')
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body, dict):
                        raise ValueError('Expected a JSON object.')
                    result = mutate(db, self.command, url.path, body)
            self.respond(200, result)
        except (ValueError, json.JSONDecodeError) as error:
            self.respond(400, {'error': str(error)})
        except LookupError as error:
            self.respond(404, {'error': str(error)})
        except sqlite3.Error:
            self.respond(500, {'error': 'Database operation failed. Check the server database and try again.'})

    def do_GET(self):
        if urlsplit(self.path).path.startswith('/api/'):
            self.api()
        else:
            super().do_GET()

    do_POST = api
    do_PATCH = api
    do_DELETE = api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--database', type=Path, default=DEFAULT_DB, help='Working SQLite database path')
    args = parser.parse_args()
    initialize(args.database)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, db_path=args.database))
    print(f'F1 Analytics: http://127.0.0.1:{server.server_port}\nDatabase: {args.database}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()