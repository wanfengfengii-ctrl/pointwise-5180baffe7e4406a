from copy import deepcopy

from tests import LiveCase


class TestSettlement(LiveCase):
    def test_reject_mixed_revision_submission(self):
        first = self.create(self.release())
        second = self.create(self.release(1))
        original = self.identity(first, 'left', 'A', 'original-left')
        legitimate = self.identity(second, 'right', 'B2', 'another-right')
        self.accept(original)
        self.accept(legitimate)
        self.complete(legitimate)
        wrong_revision = {**original, 'revision_id': second['revision_id']}
        wrong_comparison = self.identity(second, 'left', 'A2', original['request_id'])
        wrong_specimen = {**original, 'specimen_id': 'B'}
        for wrong in (wrong_revision, wrong_comparison, wrong_specimen):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.complete(wrong, 409)['error']['code'], 'request_conflict')
        self.assertEqual(self.accept(wrong_revision, 409)['error']['code'], 'request_conflict')
        self.assertEqual(self.accept({**wrong_revision, 'request_id': 'fresh'}, 409)['error']['code'], 'revision_conflict')
        self.public(first, 202)
        self.public(second, 202)
        self.assertEqual(self.rows('SELECT comparison_id, request_id FROM screen_submissions'),
                         [(second['comparison_id'], legitimate['request_id'])])
        self.assertEqual(self.rows('SELECT count(*) FROM published_results'), [(0,)])
        self.assertEqual(self.rows('SELECT count(*) FROM receipts'), [(0,)])
        self.assertEqual(self.complete(original)['status'], 'partial')

    def test_preserve_revision_and_source_identity(self):
        for index, ids, references in ((0, ('A', 'B'), ('G017', 'G041')), (1, ('A2', 'B2'), ('G117', 'G141'))):
            revision_id = self.release(index)
            comparison = self.create(revision_id)
            for screen, specimen in zip(('left', 'right'), ids):
                identity = self.identity(comparison, screen, specimen, f'compare-{index}-{screen}')
                self.accept(identity)
                self.complete(identity)
            result = self.public(comparison)
            self.assertEqual(result['revision_id'], revision_id)
            self.assertEqual([item['value'] for item in result['screens']], ['碳酸钙', '碳酸钙'])
            self.assertEqual(tuple(item['specimen_id'] for item in result['screens']), ids)
            self.assertEqual(tuple(item['source']['reference'] for item in result['screens']), references)

    def test_empty_display_value_preserves_evidence(self):
        sample = deepcopy(self.samples[0])
        sample['specimens'][0]['value'] = None
        sample['specimens'][1]['value'] = ''
        draft = self.call('POST', '/api/revisions/drafts', 201, sample)
        revision = self.call('POST', f'/api/revisions/{draft["revision_id"]}/publish', 200, {})
        comparison = self.create(revision['revision_id'])
        left = self.identity(comparison, 'left', 'A', 'left-empty-value')
        right = self.identity(comparison, 'right', 'B', 'right-empty-value')
        self.accept(left)
        reused = self.accept({**right, 'specimen_id': 'A'}, 409)
        self.assertEqual(reused['error']['code'], 'specimen_already_selected')
        self.accept(right)
        for identity in (left, right):
            self.complete(identity)
        facts = self.public(comparison)['screens']
        self.assertEqual([fact['value'] for fact in facts], [None, ''])
        self.assertEqual([fact['source']['reference'] for fact in facts], ['G017', 'G041'])
