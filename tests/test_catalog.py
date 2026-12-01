from copy import deepcopy

from app.runtime.database import initialize_schema
from tests import LiveCase


class TestCatalog(LiveCase):
    def test_publish_revision_with_named_sources(self):
        first = self.release()
        published = self.call('GET', f'/api/revisions/{first}', 200)
        self.assertEqual(published['status'], 'published')
        self.assertEqual(
            [(item['id'], item['name'], item['source']) for item in published['specimens']],
            [('A', '方解石', {'id': '馆藏登记簿', 'reference': 'G017'}),
             ('B', '文石', {'id': '馆藏登记簿', 'reference': 'G041'})],
        )
        comparison = self.create(first)
        self.assertEqual(comparison['revision_id'], first)
        self.assertEqual(comparison['screens'], [
            {'screen_id': 'left', 'selection': None}, {'screen_id': 'right', 'selection': None},
        ])

    def test_reject_invalid_revision(self):
        first = self.release()
        original = self.call('GET', f'/api/revisions/{first}', 200)
        repeat = self.call('POST', f'/api/revisions/{first}/publish', 409, {})
        self.assertEqual(repeat['error']['code'], 'already_published')
        self.assertEqual(self.call('POST', '/api/revisions/999/publish', 404, {})['error']['code'], 'unknown_revision')

        missing_source = deepcopy(self.samples[0])
        del missing_source['specimens'][0]['source']['reference']
        unknown_member = {**self.samples[0], 'members': ['A', 'Z']}
        duplicate_members = {**self.samples[0], 'members': ['A', 'A']}
        duplicate_specimen = {**self.samples[0], 'specimens': [self.samples[0]['specimens'][0]] * 2}
        for invalid, code in (
            (missing_source, 'required_text'), (unknown_member, 'unknown_member'),
            (duplicate_members, 'duplicate_member'), (duplicate_specimen, 'duplicate_specimen'),
        ):
            with self.subTest(code=code):
                self.assertEqual(self.call('POST', '/api/revisions/drafts', 422, invalid)['error']['code'], code)
        self.assertEqual(self.rows('SELECT id, status FROM revisions'), [(first, 'published')])

        incomplete = {**self.samples[0], 'members': ['A'], 'specimens': self.samples[0]['specimens'][:1]}
        draft = self.call('POST', '/api/revisions/drafts', 201, incomplete)
        path = f'/api/revisions/{draft["revision_id"]}/publish'
        self.assertEqual(self.call('POST', path, 409, {})['error']['code'], 'incomplete_revision')
        self.assertEqual(self.rows('SELECT status FROM revisions WHERE id = ?', (draft['revision_id'],)), [('draft',)])
        self.assertEqual(self.call('GET', f'/api/revisions/{first}', 200), original)

    def test_snapshot_after_release(self):
        first = self.release()
        second = self.release(1)
        first_view = self.call('GET', f'/api/revisions/{first}', 200)
        second_view = self.call('GET', f'/api/revisions/{second}', 200)
        self.assertEqual([item['source']['reference'] for item in first_view['specimens']], ['G017', 'G041'])
        self.assertEqual([item['source']['reference'] for item in second_view['specimens']], ['G117', 'G141'])
        self.assertEqual(first_view['specimens'][0]['source']['id'], second_view['specimens'][0]['source']['id'])

    def test_repeat_initialize(self):
        first = self.release()
        custom = {**self.samples[1], 'title': '编目员保留的巡展草稿'}
        draft = self.call('POST', '/api/revisions/drafts', 201, custom)
        original = self.call('GET', f'/api/revisions/{first}', 200)
        initialize_schema(self.database)
        initialize_schema(self.database)
        self.assertEqual(self.call('GET', f'/api/revisions/{first}', 200), original)
        self.assertEqual(self.rows('SELECT id, title, status FROM revisions ORDER BY id'), [
            (first, self.samples[0]['title'], 'published'),
            (draft['revision_id'], custom['title'], 'draft'),
        ])
        published = self.call('POST', f'/api/revisions/{draft["revision_id"]}/publish', 200, {})
        self.assertEqual(published['specimens'], draft['specimens'])
