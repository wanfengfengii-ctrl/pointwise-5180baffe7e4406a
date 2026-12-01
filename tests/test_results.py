from tests import LiveCase


class TestResults(LiveCase):
    def selections(self):
        comparison = self.create(self.release())
        left = self.identity(comparison, 'left', 'A', 'result-left')
        right = self.identity(comparison, 'right', 'B', 'result-right')
        for identity in (left, right):
            self.accept(identity)
        return comparison, left, right

    def test_public_query_hides_partial_results(self):
        comparison, left, right = self.selections()
        self.complete(right)
        self.assertEqual(self.public(comparison, 202), {'status': 'pending', 'comparison_id': comparison['comparison_id']})
        page = self.client.request('GET', comparison['public_url'])
        self.assertEqual(page.status, 202)
        self.assertIn('比对结果待查', page.text)
        for secret in ('文石', 'G041', '馆藏登记簿'):
            self.assertNotIn(secret, page.text)
        self.assertEqual(self.public({'comparison_id': 999}, 404), {'status': 'not_found', 'comparison_id': 999})
        self.assertEqual(self.reopen({**right, 'request_id': 'unknown'}, 404)['error']['code'], 'unknown_request')
        self.assertEqual(self.reopen({**right, 'specimen_id': 'A'}, 409)['error']['code'], 'request_conflict')
        self.assertIsNone(self.reopen(left, 202)['outcome'])
        self.assertEqual(self.rows('SELECT count(*) FROM retrieval_events'), [(0,)])
        self.assertEqual(self.rows('SELECT count(*) FROM published_results'), [(0,)])

    def test_reopen_mismatched(self):
        comparison, left, right = self.selections()
        self.complete(left)
        self.complete(right)
        receipt = self.reopen(left)['receipt']
        for mismatched in ({**left, 'specimen_id': 'B'}, {**left, 'screen_id': 'right'}):
            self.assertEqual(self.reopen(mismatched, 409)['error']['code'], 'request_conflict')
        self.assertEqual(self.rows('SELECT receipt_id, request_id FROM retrieval_events'),
                         [(receipt['receipt_id'], left['request_id'])])
        self.assertEqual(self.public(comparison)['status'], 'published')

    def test_failed_result(self):
        comparison, left, right = self.selections()
        self.complete(left)
        failure = self.complete(right, result='failed', failure='specimen_unavailable')
        expected = {'status': 'failed', 'comparison_id': comparison['comparison_id'], 'failure': 'specimen_unavailable'}
        self.assertEqual(self.public(comparison, 409), expected)
        self.assertEqual(self.reopen(right, 409), {
            'status': 'failed', 'identity': right, 'outcome': failure, 'failure': 'specimen_unavailable',
        })
        self.assertEqual(self.reopen(left, 409)['failure'], 'specimen_unavailable')
        page = self.client.request('GET', comparison['public_url'])
        self.assertEqual(page.status, 409)
        self.assertNotIn('G017', page.text)
        self.assertEqual(self.rows('SELECT count(*) FROM retrieval_events'), [(0,)])
        self.assertEqual(self.rows('SELECT count(*) FROM receipts'), [(0,)])

    def test_retrieval_returns_immutable_receipt(self):
        comparison, left, right = self.selections()
        self.complete(right)
        self.complete(left)
        original = self.reopen(right)
        self.assertEqual(original['result'], self.public(comparison))
        self.assertEqual(self.reopen(right), original)
        self.assertEqual(self.reopen(left), original)
        self.assertEqual(self.rows('SELECT comparison_id, receipt_id FROM receipts'),
                         [(comparison['comparison_id'], original['receipt']['receipt_id'])])

    def test_history_after_release(self):
        first, left, right = self.selections()
        self.complete(right)
        self.complete(left)
        original = self.reopen(left)
        second = self.create(self.release(1))
        for screen, specimen in (('left', 'A2'), ('right', 'B2')):
            identity = self.identity(second, screen, specimen, f'new-{screen}')
            self.accept(identity)
            self.complete(identity)
        new_result = self.public(second)
        self.assertEqual([screen['source']['reference'] for screen in new_result['screens']], ['G117', 'G141'])
        self.assertEqual(self.public(first), original['result'])
        self.assertEqual(self.reopen(left), original)
        old_page = self.client.request('GET', first['public_url'])
        self.assertIn('G041', old_page.text)
        self.assertIn('G017', old_page.text)
        self.assertNotIn('G141', old_page.text)

    def test_receipt_retrieval_events(self):
        comparison, left, right = self.selections()
        self.reopen(right, 202)
        self.complete(left)
        self.complete(right)
        self.public(comparison)
        self.assertEqual(self.rows('SELECT count(*) FROM retrieval_events'), [(0,)])
        issued = self.reopen(right)['receipt']['receipt_id']
        self.reopen(left)
        self.reopen(right)
        self.assertEqual(self.rows('SELECT receipt_id, request_id FROM retrieval_events ORDER BY id'),
                         [(issued, right['request_id']), (issued, left['request_id']), (issued, right['request_id'])])
