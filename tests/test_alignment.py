import json

from app.runtime.fixtures import HttpClient
from app.runtime.server import build_application, running_server
from tests import LiveCase

ALIGNMENT_SAMPLE = {
    'title': '矿物照片定位格练习目录',
    'specimens': [
        {'id': 'A', 'name': '方解石', 'value': '碳酸钙', 'source': {'id': '馆藏登记簿', 'reference': 'G017'}},
        {'id': 'B', 'name': '文石', 'value': '碳酸钙', 'source': {'id': '馆藏登记簿', 'reference': 'G041'}},
        {'id': 'C', 'name': '石英', 'source': {'id': '馆藏登记簿', 'reference': 'G088'}},
        {'id': 'D', 'name': '云母', 'source': {'id': '馆藏登记簿', 'reference': 'G103'}},
        {'id': 'E', 'name': '长石', 'source': {'id': '馆藏登记簿', 'reference': 'G142'}},
    ],
    'members': ['A', 'B', 'C', 'D', 'E'],
}


class AlignmentCase(LiveCase):
    def released(self):
        draft = self.call('POST', '/api/revisions/drafts', 201, ALIGNMENT_SAMPLE)
        return self.call('POST', f'/api/revisions/{draft["revision_id"]}/publish', 200, {})['revision_id']

    def measure(self, revision, left, left_grid, right, right_grid, request):
        comparison = self.call('POST', '/api/comparisons', 201,
                               {'revision_id': revision, 'mode': 'alignment'})
        number = comparison['comparison_id']
        identities = {}
        for screen, specimen in (('left', left), ('right', right)):
            identity = self.identity(comparison, screen, specimen, f'{request}-{screen}')
            identities[screen] = identity
            self.accept(identity)
        for screen, grid in (('left', left_grid), ('right', right_grid)):
            command = {**identities[screen], 'result': 'completed', 'reading': grid}
            self.call('POST', f'/api/comparisons/{number}/completions', 200, command)
        result = self.public(comparison)
        self.assertEqual(result['measurement']['delta'], right_grid - left_grid)
        return number

    def state(self, revision):
        return self.call('GET', f'/api/alignment/revisions/{revision}', 200)

    def adjust(self, revision, status=200, **payload):
        return self.call('POST', f'/api/alignment/revisions/{revision}/evidence', status, payload)

    def preview(self, revision, start, end, status=200):
        return self.call(
            'GET', f'/api/alignment/revisions/{revision}/preview'
                   f'?from_specimen_id={start}&to_specimen_id={end}', status)

    def issue(self, revision, preview, status=201):
        keys = ('from_specimen_id', 'to_specimen_id', 'basis_token')
        return self.call('POST', f'/api/alignment/revisions/{revision}/sheets', status,
                         {key: preview[key] for key in keys})


class TestAlignmentComparison(AlignmentCase):
    def test_readings_and_directed_delta(self):
        revision = self.released()
        comparison = self.call('POST', '/api/comparisons', 201,
                               {'revision_id': revision, 'mode': 'alignment'})
        number = comparison['comparison_id']
        self.assertEqual(comparison['mode'], 'alignment')
        left = self.identity(comparison, 'left', 'A', 'grid-left')
        right = self.identity(comparison, 'right', 'C', 'grid-right')
        for identity in (left, right):
            self.accept(identity)
        self.call('POST', f'/api/comparisons/{number}/completions', 200,
                  {**right, 'result': 'completed', 'reading': 5})
        self.call('POST', f'/api/comparisons/{number}/completions', 200,
                  {**left, 'result': 'completed', 'reading': 0})
        result = self.public(comparison)
        self.assertEqual(result['measurement'], {'delta': 5})
        self.assertEqual([(item['screen_id'], item['reading']) for item in result['screens']],
                         [('right', 5), ('left', 0)])
        self.assertEqual([item['completion_sequence'] for item in result['screens']], [1, 2])
        replay = self.call('POST', f'/api/comparisons/{number}/completions', 200,
                           {**right, 'result': 'completed', 'reading': 5})
        self.assertEqual(replay['completion_sequence'], 1)
        changed = self.call('POST', f'/api/comparisons/{number}/completions', 409,
                            {**right, 'result': 'completed', 'reading': 6})
        self.assertEqual(changed['error']['code'], 'reading_conflict')
        self.assertEqual(self.public(comparison), result)

    def test_missing_or_invalid_reading(self):
        revision = self.released()
        comparison = self.call('POST', '/api/comparisons', 201,
                               {'revision_id': revision, 'mode': 'alignment'})
        number = comparison['comparison_id']
        left = self.identity(comparison, 'left', 'A', 'bad-left')
        right = self.identity(comparison, 'right', 'B', 'bad-right')
        for identity in (left, right):
            self.accept(identity)
        for reading in (None, '+3', 3.0, True):
            payload = {**left, 'result': 'completed'}
            if reading is not None:
                payload['reading'] = reading
            failure = self.call('POST', f'/api/comparisons/{number}/completions', 422, payload)
            self.assertEqual(failure['error']['code'], 'invalid_reading')
        self.call('POST', f'/api/comparisons/{number}/completions', 200,
                  {**left, 'result': 'completed', 'reading': -2})
        self.call('POST', f'/api/comparisons/{number}/completions', 200,
                  {**right, 'result': 'completed', 'reading': 7})
        self.assertEqual(self.public(comparison)['measurement']['delta'], 9)

    def test_normal_mode_ignores_reading(self):
        revision = self.released()
        comparison = self.call('POST', '/api/comparisons', 201, {'revision_id': revision})
        number = comparison['comparison_id']
        self.assertNotIn('mode', comparison)
        left = self.identity(comparison, 'left', 'A', 'normal-left')
        right = self.identity(comparison, 'right', 'B', 'normal-right')
        for identity in (left, right):
            self.accept(identity)
        self.call('POST', f'/api/comparisons/{number}/completions', 200,
                  {**right, 'result': 'completed'})
        self.call('POST', f'/api/comparisons/{number}/completions', 200,
                  {**left, 'result': 'completed', 'reading': 'ignored'})
        result = self.public(comparison)
        self.assertNotIn('measurement', result)
        self.assertNotIn('reading', result['screens'][0])

    def test_html_reading_form(self):
        revision = self.released()
        comparison = self.call('POST', '/api/comparisons', 201,
                               {'revision_id': revision, 'mode': 'alignment'})
        number = comparison['comparison_id']
        left = self.identity(comparison, 'left', 'A', 'html-left')
        right = self.identity(comparison, 'right', 'C', 'html-right')
        for identity in (left, right):
            self.accept(identity)
        page = self.client.request('GET', f'/workbench/{number}/screens/left')
        self.assertEqual(page.status, 200)
        self.assertIn('name="reading"', page.text)
        finish = self.client.request('POST', f'/workbench/{number}/screens/left/finish',
                                     {**left, 'result': 'completed', 'reading': '+2'}, form=True)
        self.assertEqual(finish.status, 200)
        self.assertIn('data-status="partial"', finish.text)
        bad = self.client.request('POST', f'/workbench/{number}/screens/right/finish',
                                  {**right, 'result': 'completed', 'reading': '1.5'}, form=True)
        self.assertEqual(bad.status, 422)
        good = self.client.request('POST', f'/workbench/{number}/screens/right/finish',
                                   {**right, 'result': 'completed', 'reading': '7'}, form=True)
        self.assertEqual(good.status, 200)
        result = self.public(comparison)
        self.assertEqual(result['measurement']['delta'], 5)
        page = self.client.request('GET', f'/results/{number}')
        self.assertIn('data-delta="5"', page.text)


class TestAlignmentEvidence(AlignmentCase):
    def test_activate_disable_and_contradiction(self):
        revision = self.released()
        ab = self.measure(revision, 'A', 0, 'B', 2, 'ab')
        bc = self.measure(revision, 'B', 0, 'C', 3, 'bc')
        ac6 = self.measure(revision, 'A', 0, 'C', 6, 'ac6')
        de = self.measure(revision, 'D', 3, 'E', -1, 'de')
        self.assertEqual(self.state(revision)['active_measurement_ids'], [])
        self.adjust(revision, 200, activate=ab)
        self.adjust(revision, 200, activate=bc)
        self.assertEqual(self.state(revision)['active_measurement_ids'], [ab, bc])
        conflict = self.adjust(revision, 409, activate=ac6)
        self.assertEqual(conflict['error']['code'], 'evidence_conflict')
        self.assertEqual(self.state(revision)['active_measurement_ids'], [ab, bc])
        self.assertEqual(self.public({'comparison_id': ac6})['status'], 'published')
        self.adjust(revision, 200, activate=de)
        self.adjust(revision, 200, disable=de)
        reverse = self.preview(revision, 'C', 'A')
        self.assertEqual((reverse['delta'], reverse['basis']), (-5, [bc, ab]))
        self.assertEqual(self.preview(revision, 'A', 'D', 409)['error']['code'], 'not_connected')

    def test_whole_swap_and_zero_loop(self):
        revision = self.released()
        ab = self.measure(revision, 'A', 0, 'B', 2, 'ab')
        bc = self.measure(revision, 'B', 0, 'C', 3, 'bc')
        ac5 = self.measure(revision, 'A', 0, 'C', 5, 'ac5')
        self.adjust(revision, 200, activate=ab)
        self.adjust(revision, 200, activate=bc)
        swapped = self.adjust(revision, 200, disable=bc, activate=ac5)
        self.assertEqual(swapped['active_measurement_ids'], [ab, ac5])
        self.assertEqual(self.preview(revision, 'A', 'C')['basis'], [ac5])
        self.assertEqual(self.preview(revision, 'C', 'A')['basis'], [ac5])
        self.adjust(revision, 409, activate=ab)

    def test_foreign_and_unknown_measurement(self):
        revision = self.released()
        other = self.released_second()
        foreign = self.measure(other, 'A', 0, 'B', 2, 'foreign')
        self.adjust(revision, 409, activate=foreign)
        self.assertEqual(self.adjust(revision, 404, activate=999)['error']['code'], 'unknown_measurement')
        self.assertEqual(self.adjust(revision, 422, activate='x')['error']['code'], 'invalid_measurement')

    def released_second(self):
        draft = self.call('POST', '/api/revisions/drafts', 201, {**ALIGNMENT_SAMPLE, 'title': '第二版'})
        return self.call('POST', f'/api/revisions/{draft["revision_id"]}/publish', 200, {})['revision_id']


class TestAlignmentSheets(AlignmentCase):
    def prepare(self):
        revision = self.released()
        self.ab = self.measure(revision, 'A', 0, 'B', 2, 'ab')
        self.bc = self.measure(revision, 'B', 0, 'C', 3, 'bc')
        self.ac5 = self.measure(revision, 'A', 0, 'C', 5, 'ac5')
        self.de = self.measure(revision, 'D', 3, 'E', -1, 'de')
        self.adjust(revision, 200, activate=self.ab)
        self.adjust(revision, 200, activate=self.bc)
        return revision

    def test_issue_and_fixed_commitment(self):
        revision = self.prepare()
        preview = self.preview(revision, 'A', 'C')
        self.assertEqual((preview['delta'], preview['basis']), (5, [self.ab, self.bc]))
        sheet = self.issue(revision, preview)
        self.assertEqual(sheet['policy'], 'fixed')
        self.assertEqual(sheet['original_basis'], [self.ab, self.bc])
        self.assertEqual(self.state(revision)['sheet_id'], sheet['sheet_id'])
        self.assertEqual(self.issue(revision, preview, 409)['error']['code'], 'sheet_exists')
        violation = self.adjust(revision, 409, disable=self.bc)
        self.assertEqual(violation['error']['code'], 'sheet_commitment')
        self.assertEqual(self.state(revision)['active_measurement_ids'], [self.ab, self.bc])
        self.adjust(revision, 200, activate=self.de)
        self.adjust(revision, 200, disable=self.de)
        swapped = self.adjust(revision, 409, disable=self.bc, activate=self.ac5)
        self.assertEqual(swapped['error']['code'], 'sheet_commitment')
        self.assertEqual(self.call('GET', f'/api/alignment/sheets/{sheet["sheet_id"]}', 200), sheet)
        reopened = build_application(self.database)
        with running_server(reopened) as address:
            response = HttpClient(address).request('GET', f'/api/alignment/sheets/{sheet["sheet_id"]}')
        self.assertEqual(response.status, 200)
        self.assertEqual(response.json(), sheet)

    def test_stale_preview_rejects_even_with_equal_delta(self):
        revision = self.released()
        self.ab = self.measure(revision, 'A', 0, 'B', 2, 'ab')
        self.bc = self.measure(revision, 'B', 0, 'C', 3, 'bc')
        self.ac5 = self.measure(revision, 'A', 0, 'C', 5, 'ac5')
        self.adjust(revision, 200, activate=self.ab)
        self.adjust(revision, 200, activate=self.bc)
        old = self.preview(revision, 'A', 'C')
        self.adjust(revision, 200, activate=self.ac5)
        self.adjust(revision, 200, disable=self.bc)
        stale = self.issue(revision, old, 409)
        self.assertEqual(stale['error']['code'], 'stale_preview')
        self.assertEqual((stale['current']['delta'], stale['current']['basis']), (5, [self.ac5]))
        fresh = self.issue(revision, self.preview(revision, 'A', 'C'), 201)
        self.assertEqual(fresh['original_basis'], [self.ac5])
        self.adjust(revision, 409, disable=self.ac5)

    def test_stale_preview_disconnected(self):
        revision = self.released()
        self.ab = self.measure(revision, 'A', 0, 'B', 2, 'ab')
        self.bc = self.measure(revision, 'B', 0, 'C', 3, 'bc')
        self.adjust(revision, 200, activate=self.ab)
        self.adjust(revision, 200, activate=self.bc)
        old = self.preview(revision, 'A', 'C')
        self.adjust(revision, 200, disable=self.bc)
        stale = self.issue(revision, old, 409)
        self.assertEqual(stale['error']['code'], 'stale_preview')
        self.assertIsNone(stale['current'])
        self.assertEqual(self.preview(revision, 'A', 'C', 409)['error']['code'], 'not_connected')

    def test_html_sheet_and_rejection(self):
        revision = self.prepare()
        preview_page = self.client.request(
            'GET', f'/alignment/revisions/{revision}/preview'
                   f'?from_specimen_id=A&to_specimen_id=C')
        self.assertEqual(preview_page.status, 200)
        self.assertIn('name="basis_token"', preview_page.text)
        issued = self.issue(revision, self.preview(revision, 'A', 'C'))
        page = self.client.request('GET', f'/alignment/sheets/{issued["sheet_id"]}')
        self.assertEqual(page.status, 200)
        for text in ('定位格练习单', 'data-policy="fixed"', 'data-delta="5"', '领单原据', '当前依据'):
            self.assertIn(text, page.text)
        rejection = HttpClient(self.client.base_url).request(
            'POST', f'/alignment/revisions/{revision}/sheets',
            {'from_specimen_id': 'A', 'to_specimen_id': 'C',
             'basis_token': self.preview(revision, 'A', 'C')['basis_token']}, form=True)
        self.assertEqual(rejection.status, 409)
        self.assertIn('已有在用练习单', rejection.text)
        staff = self.client.request('GET', f'/alignment/revisions/{revision}')
        self.assertEqual(staff.status, 200)
        self.assertIn('固定', staff.text)
