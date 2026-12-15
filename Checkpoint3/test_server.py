"""Database integration checks against an isolated copy of the supplied data."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from server import SOURCE, connect, initialize, mutate, read_data


SEASONS = range(2014, 2027)   # seasons loaded in f1-source.sqlite3
NO_DATA_SEASON = 2013        # a season with no races in the database
DRIVER_COUNT = 65            # driver IDs run 1..65


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'test.sqlite3'
        self.source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
        initialize(self.path)
        self.db = connect(self.path)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()
        self.assertEqual(self.source_hash, hashlib.sha256(SOURCE.read_bytes()).hexdigest())

    def query(self, route, **params):
        return read_data(self.db, '/api/' + route, {k: [str(v)] for k, v in params.items()})

    def test_rankings_and_view_match_raw_results(self):
        for season in SEASONS:
            rankings = self.query('rankings', season=season)
            self.assertEqual([r['points'] for r in rankings], sorted([r['points'] for r in rankings], reverse=True))
            for row in rankings:
                summary = self.query('summary', driver=row['driver_id'], season=season)[0]
                self.assertEqual((summary['total_points'], summary['recorded_starts'], summary['wins']),
                                 (row['points'], row['starts'], row['wins']))
            expected = self.db.execute('''SELECT COALESCE(SUM(points),0) FROM Result
                JOIN Race USING(race_id) JOIN Season USING(season_id) WHERE season_year=?''', (season,)).fetchone()[0]
            self.assertEqual(sum(r['points'] for r in rankings), expected)
        self.assertEqual(self.query('rankings', season=NO_DATA_SEASON), [])
        self.assertEqual(self.query('summary', driver=1, season=NO_DATA_SEASON), [])
        self.assertTrue(self.db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='Checkpoint2_Driver_Season_Summary'").fetchone())

    def test_teammates_use_only_shared_races(self):
        for season in SEASONS:
            for pair in self.query('teammates', season=season):
                shared = self.query('shared-races', season=season, first=pair['first_id'], second=pair['second_id'], team=pair['team_id'])
                self.assertEqual(len(shared), pair['shared_races'])
                self.assertEqual(pair['shared_races'], pair['first_ahead'] + pair['second_ahead'] + pair['both_retired'] + pair['ties'])
                first_ahead = sum(r['first_finish'] is not None and (r['second_finish'] is None or r['first_finish'] < r['second_finish']) for r in shared)
                self.assertEqual(first_ahead, pair['first_ahead'])
        self.assertEqual(self.query('teammates', season=NO_DATA_SEASON), [])

    def test_best_circuit_finishes_and_empty_driver(self):
        for driver in range(1, DRIVER_COUNT + 1):
            results = self.query('circuits', driver=driver)
            self.assertEqual(len({r['circuit_name'] for r in results}), len(results))
            for result in results:
                expected = self.db.execute('''SELECT res.finish_position,r.race_date FROM Result res
                    JOIN Race r USING(race_id) JOIN Circuit c USING(circuit_id)
                    WHERE res.driver_id=? AND c.circuit_name=? AND res.finish_position IS NOT NULL
                    ORDER BY res.finish_position,r.race_date,r.race_id LIMIT 1''', (driver, result['circuit_name'])).fetchone()
                self.assertEqual((result['best_finish'], result['race_date']), tuple(expected))
        self.assertEqual(self.query('circuits', driver=99999), [])

    def test_sponsor_lifecycle_persistence_and_protection(self):
        baseline = self.query('sponsors')
        created = mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': "Demo ' <sponsor>", 'industry': 'Technology'})
        sponsor_id = created['sponsor_id']
        self.db.commit()
        with connect(self.path) as second:
            self.assertEqual(second.execute('SELECT industry FROM Sponsor WHERE sponsor_id=?', (sponsor_id,)).fetchone()[0], 'Technology')
        mutate(self.db, 'PATCH', f'/api/sponsors/{sponsor_id}', {'industry': 'Analytics'})
        self.assertEqual(self.query('sponsors')[0]['industry'], 'Analytics')
        mutate(self.db, 'DELETE', f'/api/sponsors/{sponsor_id}', {})
        self.assertEqual(self.query('sponsors'), baseline)
        for method in ('PATCH', 'DELETE'):
            with self.assertRaises(ValueError):
                mutate(self.db, method, '/api/sponsors/1', {'industry': 'Changed'})
        with self.assertRaises(ValueError):
            mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': ' ', 'industry': 'Tech'})
        with self.assertRaises(ValueError):
            self.query('rankings', season="2024 OR 1=1")


    def test_result_correction_validation_and_restore(self):
        season = 2014
        races = self.query('races', season=season)
        self.assertEqual(len(races), self.db.execute(
            'SELECT COUNT(*) FROM Race JOIN Season USING(season_id) WHERE season_year=?', (season,)).fetchone()[0])
        race = races[0]['race_id']
        before = self.query('race-results', race=race)
        self.assertTrue(before and not any(r['modified'] for r in before))
        winner, second = before[0], before[1]
        self.assertEqual((winner['finish_position'], second['finish_position']), (1, 2))

        def patch(row, **changes):
            body = {'finish_position': row['finish_position'], 'points': row['points'], 'status': row['status']}
            return mutate(self.db, 'PATCH', f"/api/results/{race}/{row['driver_id']}", {**body, **changes})

        def points_in_rankings():
            return {r['driver_id']: r['points'] for r in self.query('rankings', season=season)}

        # A valid correction is saved, flagged, and flows into the rankings.
        ranked = points_in_rankings()
        self.assertEqual(patch(winner, points=12.5)['changes'], 1)
        after = {r['driver_id']: r for r in self.query('race-results', race=race)}
        self.assertEqual(after[winner['driver_id']]['points'], 12.5)
        self.assertTrue(after[winner['driver_id']]['modified'])
        self.assertFalse(after[second['driver_id']]['modified'])
        self.assertEqual(points_in_rankings()[winner['driver_id']], ranked[winner['driver_id']] - winner['points'] + 12.5)

        # Invalid corrections are rejected and change nothing.
        invalid = [
            dict(points=-1), dict(points=61), dict(points=0.3), dict(points=None), dict(points=True),
            dict(status='Bogus'), dict(status=None),
            dict(finish_position=0), dict(finish_position=99), dict(finish_position=1.5),
            dict(finish_position=None),                      # Finished needs a position
            dict(status='Retired'),                          # Retired cannot keep a position
        ]
        for changes in invalid:
            with self.assertRaises(ValueError, msg=changes):
                patch(winner, **changes)
        with self.assertRaisesRegex(ValueError, 'already held'):
            patch(second, finish_position=1)
        with self.assertRaises(LookupError):
            mutate(self.db, 'PATCH', f'/api/results/{race}/99999', {'finish_position': 1, 'points': 0, 'status': 'Finished'})
        with self.assertRaises(ValueError):
            mutate(self.db, 'PATCH', '/api/results/abc/1', {})
        self.assertEqual(points_in_rankings()[winner['driver_id']], ranked[winner['driver_id']] - winner['points'] + 12.5)

        # Marking a driver unclassified clears the position; restore brings the original back.
        patch(winner, finish_position=None, status='Disqualified', points=0)
        row = {r['driver_id']: r for r in self.query('race-results', race=race)}[winner['driver_id']]
        self.assertEqual((row['finish_position'], row['status'], row['modified']), (None, 'Disqualified', True))
        self.assertEqual(mutate(self.db, 'POST', f"/api/results/{race}/{winner['driver_id']}/restore", {})['changes'], 1)
        self.assertEqual(self.query('race-results', race=race), before)
        self.assertEqual(points_in_rankings(), ranked)
        with self.assertRaises(ValueError):  # a driver who was not in the race has no original to restore
            mutate(self.db, 'POST', f'/api/results/{race}/99999/restore', {})


    def test_team_profile_matches_raw_tables(self):
        options = self.query('options')
        self.assertEqual(len(options['teams']), self.db.execute('SELECT COUNT(*) FROM Team').fetchone()[0])
        for team in options['teams']:
            profile = self.query('team-profile', team=team['team_id'])
            self.assertEqual(profile['team']['team_name'], team['team_name'])
            self.assertTrue(profile['seasons'])
            # Season rows add up to the raw Result rows for this team.
            raw = self.db.execute('''SELECT COUNT(DISTINCT race_id), SUM(points),
                SUM(finish_position = 1), SUM(finish_position <= 3) FROM Result WHERE team_id=?''', (team['team_id'],)).fetchone()
            self.assertEqual((sum(s['races'] for s in profile['seasons']), sum(s['points'] for s in profile['seasons']),
                              sum(s['wins'] for s in profile['seasons']), sum(s['podiums'] for s in profile['seasons'])), tuple(raw))
            years = [s['season_year'] for s in profile['seasons']]
            self.assertEqual(years, sorted(set(years)))
            # Every season has an engine supplier, and drivers/sponsors match the raw link tables.
            self.assertTrue(all(s['engine'] for s in profile['seasons']), team['team_name'])
            self.assertEqual(len(profile['drivers']), self.db.execute('SELECT COUNT(*) FROM Drives_For WHERE team_id=?', (team['team_id'],)).fetchone()[0])
            self.assertEqual(len(profile['sponsors']), self.db.execute('SELECT COUNT(*) FROM Sponsored_By WHERE team_id=?', (team['team_id'],)).fetchone()[0])

        # Known history: Red Bull's engine supplier changes over time and its sponsors are listed.
        red_bull = next(t['team_id'] for t in options['teams'] if t['team_name'] == 'Red Bull')
        profile = self.query('team-profile', team=red_bull)
        engines = {s['season_year']: s['engine'] for s in profile['seasons']}
        self.assertEqual((engines[2015], engines[2016], engines[2019], engines[2022]), ('Renault', 'TAG Heuer', 'Honda', 'RBPT'))
        self.assertEqual({s['sponsor_name'] for s in profile['sponsors']}, {'Oracle', 'Mobil 1'})
        verstappen = next(d for d in profile['drivers'] if d['driver'] == 'Max Verstappen')
        self.assertIsNone(verstappen['end_date'])

        with self.assertRaises(LookupError):
            self.query('team-profile', team=99999)
        with self.assertRaises(ValueError):
            self.query('team-profile', team='1 OR 1=1')

    def test_search_matches_drivers_teams_and_circuits(self):
        def search(q):
            return self.query('search', q=q)
        empty = {'drivers': [], 'teams': [], 'circuits': []}
        hamilton = search('hamilton')['drivers']
        self.assertEqual([d['name'] for d in hamilton], ['Lewis Hamilton'])
        self.assertEqual((hamilton[0]['first_year'], hamilton[0]['last_year']), (2014, 2026))
        # Case and accents do not matter; partial names and "first last" order work.
        self.assertEqual(search('PEREZ')['drivers'], search('Pérez')['drivers'])
        self.assertIn('Sergio Perez', [d['name'] for d in search('perez')['drivers']])
        self.assertEqual(search('max ver')['drivers'][0]['name'], 'Max Verstappen')
        self.assertEqual(search('verst')['drivers'][0]['name'], 'Max Verstappen')
        self.assertIn('Ferrari', [t['team_name'] for t in search('ferr')['teams']])
        self.assertTrue(any('Monza' in c['circuit_name'] for c in search('monza')['circuits']))
        italy = search('italy')['circuits']
        self.assertTrue(italy and all(c['country'] == 'Italy' for c in italy))
        # Too short, blank, wildcard characters and SQL-looking text are all harmless.
        for q in ('', ' ', 'a', '%%', '__', '!!', "x' OR 1=1 --", "'; DROP TABLE Driver; --"):
            self.assertEqual(search(q), empty, q)
        self.assertEqual(self.query('search'), empty)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM Driver').fetchone()[0], 65)
        with self.assertRaises(ValueError):
            search('x' * 51)
        for group in search('an').values():
            self.assertLessEqual(len(group), 8)

    def test_best_drivers_at_a_circuit(self):
        circuits = self.query('options')['circuits']
        self.assertEqual(len(circuits), self.db.execute('SELECT COUNT(*) FROM Circuit').fetchone()[0])
        for circuit in circuits:
            data = self.query('circuit-drivers', circuit=circuit['circuit_id'])
            raw = self.db.execute('''SELECT COUNT(*), SUM(finish_position = 1), SUM(finish_position <= 3), SUM(points)
                FROM Result JOIN Race USING(race_id) WHERE circuit_id=?''', (circuit['circuit_id'],)).fetchone()
            self.assertEqual((sum(r['starts'] for r in data), sum(r['wins'] for r in data),
                              sum(r['podiums'] for r in data), sum(r['points'] for r in data)), tuple(raw), circuit['circuit_name'])
            order = [(-r['wins'], -r['podiums'], -r['points']) for r in data]
            self.assertEqual(order, sorted(order))
            self.assertEqual(len({r['driver_id'] for r in data}), len(data))
        silverstone = next(c['circuit_id'] for c in circuits if 'Silverstone' in c['circuit_name'])
        best = self.query('circuit-drivers', circuit=silverstone)[0]
        self.assertEqual((best['driver'], best['wins'], best['starts']), ('Lewis Hamilton', 8, 14))
        self.assertEqual(self.query('circuit-drivers', circuit=99999), [])
        with self.assertRaises(ValueError):
            self.query('circuit-drivers', circuit='1 OR 1=1')

    def test_every_sponsor_is_linked_to_a_team(self):
        sponsors = [s for s in self.query('sponsors') if not s['is_demo']]
        self.assertEqual(len(sponsors), 8)
        for sponsor in sponsors:
            self.assertTrue(sponsor['teams'], sponsor['sponsor_name'])
        teams = {s['sponsor_name']: s['teams'] for s in sponsors}
        self.assertEqual(teams['Oracle'], 'Red Bull (2022–present)')
        self.assertEqual(teams['HP'], 'Ferrari (2024–present)')
        # A sponsor can back several teams over time: Gulf left McLaren after 2022 and joined Williams.
        self.assertEqual(teams['Gulf Oil'], 'McLaren (2020–2022); Williams (2023–present)')
        self.assertEqual(self.db.execute('''SELECT COUNT(*) FROM Sponsor s WHERE NOT EXISTS
            (SELECT 1 FROM Sponsored_By b WHERE b.sponsor_id = s.sponsor_id)''').fetchone()[0], 0)
        self.assertEqual(self.db.execute('''SELECT COUNT(*) FROM Sponsored_By
            WHERE end_date IS NOT NULL AND end_date < start_date''').fetchone()[0], 0)
        # A sponsor created in the interface starts with no team link and shows a blank, not an error.
        created = mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': 'Link Test', 'industry': 'Tech'})
        self.assertIsNone(next(s for s in self.query('sponsors') if s['sponsor_id'] == created['sponsor_id'])['teams'])

    def test_admin_driver_team_race_lifecycle_and_protection(self):
        before = {t: self.db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('Driver', 'Team', 'Race', 'Result')}
        # ---- driver: add, edit, appears in lists, delete ----
        driver = mutate(self.db, 'POST', '/api/drivers', {'first_name': ' Test ', 'last_name': 'Pilot',
                        'nationality': 'Finnish', 'date_of_birth': '2000-02-29'})['id']
        listed = self.query('admin/drivers')
        self.assertEqual([r['driver_id'] for r in listed['records']], [driver])
        self.assertEqual(listed['records'][0]['first_name'], 'Test')
        self.assertEqual(listed['imported'], before['Driver'])
        self.assertIn(driver, [d['driver_id'] for d in self.query('options')['drivers']])
        self.assertEqual(self.query('search', q='pilot')['drivers'][0]['driver_id'], driver)
        mutate(self.db, 'PATCH', f'/api/drivers/{driver}', {'first_name': 'Tess', 'last_name': 'Pilot', 'nationality': ''})
        row = self.db.execute('SELECT first_name, nationality, date_of_birth FROM Driver WHERE driver_id=?', (driver,)).fetchone()
        self.assertEqual(tuple(row), ('Tess', None, None))   # blank optional fields become NULL
        for bad in ({'first_name': '', 'last_name': 'X'}, {'first_name': 'A', 'last_name': 'B', 'date_of_birth': '2023-02-30'},
                    {'first_name': 'A', 'last_name': 'B', 'date_of_birth': '12/01/2000'},
                    {'first_name': 'A', 'last_name': 'B', 'date_of_birth': '2999-01-01'},
                    {'first_name': 'A' * 51, 'last_name': 'B'}):
            with self.assertRaises(ValueError):
                mutate(self.db, 'POST', '/api/drivers', bad)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            mutate(self.db, 'POST', '/api/drivers', {'first_name': 'tess', 'last_name': 'PILOT'})
        # imported records are protected, even for a real ID
        for method, body in (('PATCH', {'first_name': 'X', 'last_name': 'Y'}), ('DELETE', {})):
            with self.assertRaisesRegex(ValueError, 'created by this interface'):
                mutate(self.db, method, '/api/drivers/1', body)
        mutate(self.db, 'DELETE', f'/api/drivers/{driver}', {})
        self.assertEqual(self.query('admin/drivers')['records'], [])
        # ---- team: add, duplicate name rejected, sponsor link blocks delete ----
        team = mutate(self.db, 'POST', '/api/teams', {'team_name': 'Test Racing', 'home_country': 'Chile'})['id']
        with self.assertRaisesRegex(ValueError, 'already exists'):
            mutate(self.db, 'POST', '/api/teams', {'team_name': 'FERRARI'})
        mutate(self.db, 'PATCH', f'/api/teams/{team}', {'team_name': 'Test Racing GP', 'home_country': 'Peru'})
        sponsor = mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': 'Link Co', 'industry': 'Tech',
                         'team_id': team, 'start_date': '2026-01-01', 'end_date': ''})['sponsor_id']
        self.assertEqual(next(s for s in self.query('sponsors') if s['sponsor_id'] == sponsor)['teams'], 'Test Racing GP (2026–present)')
        with self.assertRaisesRegex(ValueError, "1 sponsor links and can't be deleted"):
            mutate(self.db, 'DELETE', f'/api/teams/{team}', {})
        mutate(self.db, 'DELETE', f'/api/sponsors/{sponsor}', {})   # removes the link too
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM Sponsored_By WHERE sponsor_id=?', (sponsor,)).fetchone()[0], 0)
        mutate(self.db, 'DELETE', f'/api/teams/{team}', {})
        with self.assertRaisesRegex(ValueError, 'created by this interface'):
            mutate(self.db, 'DELETE', '/api/teams/1', {})
        # ---- sponsor team link: validation and edit ----
        with self.assertRaisesRegex(ValueError, 'Start date'):
            mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': 'No Date', 'industry': 'X', 'team_id': 1})
        with self.assertRaisesRegex(ValueError, 'before the start'):
            mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': 'Backwards', 'industry': 'X', 'team_id': 1,
                                                       'start_date': '2025-01-01', 'end_date': '2024-01-01'})
        sponsor = mutate(self.db, 'POST', '/api/sponsors', {'sponsor_name': 'Mover', 'industry': 'X', 'team_id': 1,
                                                             'start_date': '2025-01-01'})['sponsor_id']
        mutate(self.db, 'PATCH', f'/api/sponsors/{sponsor}', {'sponsor_name': 'Mover 2', 'industry': 'Y', 'team_id': '',
                                                               'start_date': '', 'end_date': ''})
        found = next(s for s in self.query('sponsors') if s['sponsor_id'] == sponsor)
        self.assertEqual((found['sponsor_name'], found['industry'], found['teams']), ('Mover 2', 'Y', None))
        # ---- race: validation, add, edit, delete ----
        circuit = self.db.execute('SELECT circuit_id FROM Circuit ORDER BY circuit_id LIMIT 1').fetchone()[0]
        race_body = {'race_name': 'Test Grand Prix', 'season_year': '2026', 'round_number': '30',
                     'race_date': '2026-12-31', 'circuit_id': str(circuit)}
        for change, message in (({'season_year': '1999'}, 'not in the database'), ({'race_date': '2025-12-31'}, 'fall in 2026'),
                                ({'race_date': '2026-02-30'}, 'real calendar date'), ({'round_number': '31'}, 'Round must be'),
                                ({'round_number': '1'}, 'already exists in 2026'), ({'circuit_id': '99999'}, 'valid circuit'),
                                ({'race_name': ''}, 'Race name')):
            with self.assertRaisesRegex(ValueError, message):
                mutate(self.db, 'POST', '/api/races', {**race_body, **change})
        race = mutate(self.db, 'POST', '/api/races', race_body)['id']
        listed = self.query('admin/races')['records'][0]
        self.assertEqual((listed['race_id'], listed['season_year'], listed['round_number']), (race, 2026, 30))
        self.assertEqual(next(s for s in self.query('options')['seasons'] if s['season_year'] == 2026)['races'],
                         self.db.execute("SELECT COUNT(*) FROM Race JOIN Season USING(season_id) WHERE season_year=2026").fetchone()[0])
        self.assertEqual(self.query('race-results', race=race), [])
        mutate(self.db, 'PATCH', f'/api/races/{race}', {**race_body, 'round_number': '29', 'race_name': 'Renamed GP'})
        self.assertEqual(self.db.execute('SELECT race_name, round_number FROM Race WHERE race_id=?', (race,)).fetchone()[:], ('Renamed GP', 29))
        with self.assertRaisesRegex(ValueError, 'created by this interface'):
            mutate(self.db, 'DELETE', '/api/races/1', {})
        mutate(self.db, 'DELETE', f'/api/races/{race}', {})
        # the Interface_Created table never keeps a deleted record
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Interface_Created").fetchone()[0], 0)
        after = {t: self.db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in before}
        self.assertEqual(after, before)


if __name__ == '__main__':
    unittest.main()