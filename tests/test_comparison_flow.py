from http.client import RemoteDisconnected

from app.runtime.server import build_application, running_server
from app.runtime.fixtures import HttpClient
from tests import LiveCase


class TestComparisonFlow(LiveCase):
    def prepare(self):
        comparison = self.create(self.release())
        left = self.identity(comparison, 'left', 'A', 'choose-left')
        right = self.identity(comparison, 'right', 'B', 'choose-right')
        for identity in (left, right):
            self.assertEqual(self.accept(identity), {'status': 'accepted', 'identity': identity})
        return comparison, left, right

    def test_complete_two_screens_in_actual_order(self):
        comparison, left, right = self.prepare()
        self.assertEqual(self.complete(right)['completion_sequence'], 1)
        self.assertEqual(self.complete(left)['completion_sequence'], 2)
        result = self.public(comparison)
        self.assertEqual(result['revision_id'], comparison['revision_id'])
        self.assertEqual([(item['screen_id'], item['name'], item['completion_sequence']) for item in result['screens']],
                         [('right', '文石', 1), ('left', '方解石', 2)])
        self.assertEqual(result['screens'][0]['completed_at'], result['screens'][1]['completed_at'])
        self.assertEqual(self.rows('SELECT screen_id, sequence FROM screen_submissions ORDER BY sequence'),
                         [('right', 1), ('left', 2)])

    def test_same_request_reopens_without_duplicate_completion(self):
        comparison, left, right = self.prepare()
        self.app.delivery.plan(right['request_id'], drop_response=True)
        with self.assertRaises(RemoteDisconnected):
            self.complete(right)
        self.assertEqual(self.public(comparison, 202), {'status': 'pending', 'comparison_id': comparison['comparison_id']})
        recovery = self.reopen(right, 202)
        self.assertEqual(recovery['identity'], right)
        self.assertEqual(recovery['status'], 'retryable')
        self.assertEqual(recovery['outcome'], {'status': 'partial', 'identity': right, 'completion_sequence': 1})
        self.assertEqual(self.accept(right), {'status': 'accepted', 'identity': right})
        self.assertEqual(self.complete(right), recovery['outcome'])
        self.assertEqual(self.complete(left)['status'], 'complete')
        self.assertEqual(self.rows('SELECT count(*) FROM completions'), [(1,)])
        self.assertEqual(self.rows('SELECT count(*) FROM screen_submissions'), [(2,)])

    def test_replay_after_completion(self):
        comparison, left, right = self.prepare()
        first = self.complete(right)
        second = self.complete(left)
        result = self.public(comparison)
        self.assertEqual(self.complete(right), first)
        self.assertEqual(self.complete(left), second)
        self.assertEqual(self.public(comparison), result)
        self.assertEqual(self.rows('SELECT count(*) FROM request_outcomes'), [(2,)])

    def test_confirmed_failure(self):
        comparison, left, right = self.prepare()
        first = self.complete(left)
        failure = self.complete(right, result='failed', failure='screen_unavailable')
        self.assertEqual(failure, {'status': 'failed', 'identity': right, 'failure': 'screen_unavailable'})
        self.assertEqual(self.complete(right, result='failed', failure='screen_unavailable'), failure)
        self.assertEqual(self.complete(left), first)
        self.assertEqual(self.complete(right, 409)['error']['code'], 'outcome_conflict')
        self.assertEqual(self.public(comparison, 409)['failure'], 'screen_unavailable')
        self.assertEqual(self.rows('SELECT status, failure FROM comparisons'), [('aborted', 'screen_unavailable')])
        self.assertEqual(self.rows('SELECT count(*) FROM screen_submissions'), [(1,)])
        self.assertEqual(self.rows('SELECT count(*) FROM receipts'), [(0,)])

    def test_unavailable_revision(self):
        draft = self.call('POST', '/api/revisions/drafts', 201, self.samples[0])
        for revision_id in (draft['revision_id'], 999):
            with self.subTest(revision_id=revision_id):
                response = self.call('POST', '/api/comparisons', 404, {'revision_id': revision_id})
                self.assertEqual(response['error']['code'], 'revision_unavailable')
        revision = self.release(1)
        closed = build_application(self.database, creation_open=False)
        with running_server(closed) as address:
            response = HttpClient(address).request('POST', '/api/comparisons', {'revision_id': revision})
        self.assertEqual(response.status, 409)
        self.assertEqual(response.json()['error']['code'], 'workbench_closed')
        self.assertEqual(self.rows('SELECT count(*) FROM comparisons'), [(0,)])
