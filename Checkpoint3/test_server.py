"""Database integration checks against an isolated copy of the supplied data."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from server import SOURCE, connect, initialize, mutate, read_data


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
        for season in (2023, 2024, 2025):
            rankings = self.query('rankings', season=season)
            self.assertEqual([r['points'] for r in rankings], sorted([r['points'] for r in rankings], reverse=True))
            for row in rankings:
                summary = self.query('summary', driver=row['driver_id'], season=season)[0]
                self.assertEqual((summary['total_points'], summary['recorded_starts'], summary['wins']),
                                 (row['points'], row['starts'], row['wins']))
            expected = self.db.execute('''SELECT COALESCE(SUM(points),0) FROM Result
                JOIN Race USING(race_id) JOIN Season USING(season_id) WHERE season_year=?''', (season,)).fetchone()[0]
            self.assertEqual(sum(r['points'] for r in rankings), expected)
        self.assertEqual(self.query('rankings', season=2025), [])
        self.assertEqual(self.query('summary', driver=1, season=2025), [])
        self.assertTrue(self.db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='Checkpoint2_Driver_Season_Summary'").fetchone())

    def test_teammates_use_only_shared_races(self):
        for season in (2023, 2024):
            for pair in self.query('teammates', season=season):
                shared = self.query('shared-races', season=season, first=pair['first_id'], second=pair['second_id'], team=pair['team_id'])
                self.assertEqual(len(shared), pair['shared_races'])
                self.assertEqual(pair['shared_races'], pair['first_ahead'] + pair['second_ahead'] + pair['both_retired'] + pair['ties'])
                first_ahead = sum(r['first_finish'] is not None and (r['second_finish'] is None or r['first_finish'] < r['second_finish']) for r in shared)
                self.assertEqual(first_ahead, pair['first_ahead'])
        self.assertEqual(self.query('teammates', season=2025), [])

    def test_best_circuit_finishes_and_empty_driver(self):
        for driver in range(1, 14):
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


if __name__ == '__main__':
    unittest.main()
