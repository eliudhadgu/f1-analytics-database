"""Local F1 dashboard: Python standard library + SQLite, no dependencies."""
import argparse
import json
import sqlite3
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / 'Checkpoint2' / 'Checkpoint2-dbase.sqlite3'
DEFAULT_DB = ROOT / 'data' / 'f1.sqlite3'
VIEW_SQL = '''CREATE VIEW IF NOT EXISTS Checkpoint2_Driver_Season_Summary AS
SELECT s.season_year, d.driver_id, d.first_name, d.last_name,
       COUNT(*) AS recorded_starts, SUM(res.points) AS total_points,
       SUM(CASE WHEN res.finish_position = 1 THEN 1 ELSE 0 END) AS wins
FROM Result res JOIN Driver d ON d.driver_id = res.driver_id
JOIN Race r ON r.race_id = res.race_id JOIN Season s ON s.season_id = r.season_id
GROUP BY s.season_id, s.season_year, d.driver_id, d.first_name, d.last_name'''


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


def rows(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]


def read_data(db, route, params):
    def integer(key):
        try:
            return int(params[key][0])
        except (KeyError, ValueError, IndexError):
            raise ValueError('Choose a valid ' + key.replace('_', ' ') + '.')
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
                    FROM Driver ORDER BY last_name, first_name''')}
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
        return rows(db, '''SELECT s.*, CASE WHEN d.sponsor_id IS NULL THEN 0 ELSE 1 END AS is_demo
            FROM Sponsor s LEFT JOIN Interface_Demo_Sponsor d ON d.sponsor_id=s.sponsor_id
            ORDER BY is_demo DESC, s.sponsor_id''')
    raise LookupError('Endpoint not found.')


def mutate(db, method, route, body):
    def field(key, limit):
        value = body.get(key)
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
            raise ValueError(f'{key.replace("_", " ").capitalize()} must be 1–{limit} characters.')
        return value.strip()
    if route == '/api/sponsors' and method == 'POST':
        cursor = db.execute('INSERT INTO Sponsor(sponsor_name,industry) VALUES (?,?)',
                            (field('sponsor_name', 100), field('industry', 50)))
        db.execute('INSERT INTO Interface_Demo_Sponsor VALUES (?)', (cursor.lastrowid,))
        return {'message': 'Sponsor added.', 'sponsor_id': cursor.lastrowid, 'changes': 1}
    if route.startswith('/api/sponsors/') and method in ('PATCH', 'DELETE'):
        try:
            sponsor_id = int(route.rsplit('/', 1)[1])
        except ValueError:
            raise ValueError('Invalid sponsor ID.')
        if not db.execute('SELECT 1 FROM Interface_Demo_Sponsor WHERE sponsor_id=?', (sponsor_id,)).fetchone():
            raise ValueError('Only sponsors created by this interface can be changed or deleted.')
        if method == 'PATCH':
            db.execute('UPDATE Sponsor SET industry=? WHERE sponsor_id=?', (field('industry', 50), sponsor_id))
            return {'message': 'Sponsor industry updated.', 'changes': 1}
        db.execute('DELETE FROM Sponsor WHERE sponsor_id=?', (sponsor_id,))
        return {'message': 'Sponsor deleted.', 'changes': 1}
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
