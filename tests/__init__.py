import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from app.runtime.clock import FixtureClock
from app.runtime.config import SAMPLE_DIRECTORY
from app.runtime.database import open_database
from app.runtime.fixtures import HttpClient, load_workday_samples
from app.runtime.server import build_application, running_server


class LiveCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix='exhibit-test-'))
        self.database = Path(directory) / 'exhibit.sqlite3'
        self.app = build_application(self.database, clock=FixtureClock())
        self.client = HttpClient(self.enterContext(running_server(self.app)))
        self.samples = load_workday_samples(SAMPLE_DIRECTORY)

    def call(self, method, path, status, payload=None):
        response = self.client.request(method, path, payload)
        self.assertEqual(response.status, status, (method, path, response.text))
        return response.json()

    def release(self, index=0):
        draft = self.call('POST', '/api/revisions/drafts', 201, self.samples[index])
        return self.call('POST', f'/api/revisions/{draft["revision_id"]}/publish', 200, {})['revision_id']

    def create(self, revision_id):
        return self.call('POST', '/api/comparisons', 201, {'revision_id': revision_id})

    def identity(self, comparison, screen, specimen, request):
        return {
            'comparison_id': comparison['comparison_id'], 'revision_id': comparison['revision_id'],
            'screen_id': screen, 'specimen_id': specimen, 'request_id': request,
        }

    def accept(self, identity, status=200):
        return self.call('POST', f'/api/comparisons/{identity["comparison_id"]}/requests', status, identity)

    def complete(self, identity, status=200, *, result='completed', failure=None):
        command = {**identity, 'result': result}
        if failure is not None:
            command['failure'] = failure
        return self.call('POST', f'/api/comparisons/{identity["comparison_id"]}/completions', status, command)

    def public(self, comparison, status=200):
        return self.call('GET', f'/api/results/{comparison["comparison_id"]}', status)

    def reopen(self, identity, status=200):
        return self.call('POST', f'/api/comparisons/{identity["comparison_id"]}/reopen', status, identity)

    def rows(self, statement, parameters=()):
        with closing(open_database(self.database)) as db:
            return [tuple(row) for row in db.execute(statement, parameters)]
