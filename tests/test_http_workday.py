from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from app.runtime.fixtures import run_workday_fixture
from tests import LiveCase


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.frames = {}
        self.forms = {}
        self.screen = None
        self.current_form = None
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == 'iframe':
            self.frames[attributes['name']] = attributes['src']
        if tag == 'section' and 'data-screen' in attributes:
            self.screen = attributes
        if tag == 'form':
            action = attributes['action']
            self.current_form = {'action': action, 'target': attributes.get('target'), 'fields': {}}
            self.forms[action.rsplit('/', 1)[-1]] = self.current_form
        if tag == 'input' and self.current_form and 'name' in attributes:
            self.current_form['fields'][attributes['name']] = attributes.get('value', '')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.current_form = None


class TestHttpWorkday(LiveCase):
    def post_form(self, page, action, status=200, **fields):
        form = page.forms[action]
        self.assertEqual(form['target'], '_self')
        response = self.client.request('POST', form['action'], {**form['fields'], **fields}, form=True)
        self.assertEqual(response.status, status, response.text)
        return Page(response.text)

    def test_screen_binding(self):
        revision = self.release()
        home = self.client.request('GET', '/')
        launch = Page(home.text).forms['workbench']
        opened = self.client.request('POST', launch['action'], {'revision_id': revision}, form=True)
        self.assertEqual(opened.status, 200)
        frames = Page(opened.text).frames
        self.assertEqual(set(frames), {'screen-left', 'screen-right'})
        left = Page(self.client.request('GET', frames['screen-left']).text)
        right = Page(self.client.request('GET', frames['screen-right']).text)
        self.assertEqual(left.screen['data-screen'], 'left')
        self.assertEqual(right.screen['data-screen'], 'right')
        self.assertNotEqual(left.screen['data-request'], right.screen['data-request'])
        self.assertEqual(left.screen['data-comparison'], right.screen['data-comparison'])
        self.assertEqual(left.screen['data-revision'], str(revision))
        self.assertEqual(right.screen['data-revision'], str(revision))
        self.post_form(right, 'select', 409, specimen_id='B', screen_id='left')
        left = self.post_form(left, 'select', specimen_id='A')
        right = self.post_form(right, 'select', specimen_id='B')
        for screen_name, page, specimen in (('left', left, 'A'), ('right', right, 'B')):
            fields = page.forms['finish']['fields']
            self.assertEqual(fields['screen_id'], screen_name)
            self.assertEqual(fields['specimen_id'], specimen)
            self.assertEqual(fields['comparison_id'], page.screen['data-comparison'])
            self.assertEqual(fields['revision_id'], page.screen['data-revision'])
            self.assertEqual(fields['request_id'], page.screen['data-request'])
        request_id = right.screen['data-request']
        self.app.delivery.plan(request_id, hold_response=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(self.post_form, right, 'finish')
            try:
                self.app.delivery.wait_for(request_id, 'after_commit')
                finished_left = self.post_form(left, 'finish')
                self.assertEqual(finished_left.screen['data-screen'], 'left')
                self.assertFalse(delayed.done())
            finally:
                self.app.delivery.release(request_id, 'after_commit')
            finished_right = delayed.result(timeout=6)
        self.assertEqual(finished_right.screen['data-screen'], 'right')
        self.assertEqual(finished_right.screen['data-request'], request_id)
        comparison = {'comparison_id': int(finished_right.screen['data-comparison'])}
        result = self.public(comparison)
        self.assertEqual([(screen['screen_id'], screen['specimen_id']) for screen in result['screens']],
                         [('right', 'B'), ('left', 'A')])
        recovered = self.post_form(finished_right, 'reopen')
        self.assertEqual(recovered.screen['data-request'], request_id)
        self.assertEqual(self.rows('SELECT request_id FROM retrieval_events'), [(request_id,)])

    def test_workday_actual_order_and_history(self):
        first, second = run_workday_fixture(self.client.base_url, self.app.delivery, self.samples)
        self.assertNotEqual(first['revision_id'], second['revision_id'])
        self.assertEqual(self.rows('SELECT status FROM comparisons ORDER BY id'), [('submitted',), ('submitted',)])
        self.assertEqual(self.rows('SELECT comparison_id, screen_id, sequence FROM screen_submissions ORDER BY comparison_id, sequence'),
                         [(first['comparison_id'], 'right', 1), (first['comparison_id'], 'left', 2),
                          (second['comparison_id'], 'left', 1), (second['comparison_id'], 'right', 2)])
        self.assertEqual(self.rows('SELECT request_id FROM retrieval_events ORDER BY id'), [('day-right',), ('day-right',)])
