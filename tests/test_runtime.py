from contextlib import closing

from app.runtime.clock import FixtureClock
from app.runtime.database import initialize_schema, open_database
from app.runtime.fixtures import HttpClient
from app.runtime.server import build_application, running_server
from tests import LiveCase


class TestRuntime(LiveCase):
    def test_final_write_rolls_back_and_retries(self):
        comparison = self.create(self.release())
        left = self.identity(comparison, 'left', 'A', 'rollback-left')
        right = self.identity(comparison, 'right', 'B', 'rollback-right')
        self.accept(left)
        self.accept(right)
        self.complete(left)
        with closing(open_database(self.database)) as db:
            db.execute('''CREATE TRIGGER reject_result_write BEFORE INSERT ON published_results
                          BEGIN SELECT RAISE(ABORT, 'result write unavailable'); END''')
        try:
            failure = self.complete(right, 503)
            self.assertEqual(failure['error']['code'], 'retryable')
            self.public(comparison, 202)
            self.assertEqual(self.rows('SELECT screen_id, sequence FROM screen_submissions'), [('left', 1)])
            self.assertEqual(self.rows('SELECT status FROM comparisons'), [('in_progress',)])
            self.assertEqual(self.rows('SELECT count(*) FROM receipts'), [(0,)])
            self.assertEqual(self.rows('SELECT count(*) FROM completions'), [(0,)])
            self.assertIsNone(self.reopen(right, 202)['outcome'])
        finally:
            with closing(open_database(self.database)) as db:
                db.execute('DROP TRIGGER reject_result_write')
        self.assertEqual(self.complete(right)['completion_sequence'], 2)
        self.assertEqual(self.public(comparison)['status'], 'published')
        self.assertEqual(self.rows('SELECT count(*) FROM receipts'), [(1,)])

    def test_reinitialize_and_reopen_saved_history(self):
        comparison = self.create(self.release())
        left = self.identity(comparison, 'left', 'A', 'persist-left')
        right = self.identity(comparison, 'right', 'B', 'persist-right')
        self.accept(left)
        self.accept(right)
        self.complete(right)
        self.complete(left)
        original = self.reopen(right)
        initialize_schema(self.database)
        app = build_application(self.database, clock=FixtureClock())
        with running_server(app) as address:
            client = HttpClient(address)
            reply = client.request('POST', f'/api/comparisons/{comparison["comparison_id"]}/reopen', right)
            self.assertEqual(reply.status, 200)
            self.assertEqual(reply.json(), original)
            public = client.request('GET', f'/api/results/{comparison["comparison_id"]}')
            self.assertEqual(public.status, 200)
            self.assertEqual(public.json(), original['result'])
        self.assertEqual(self.rows('SELECT count(*) FROM retrieval_events'), [(2,)])
