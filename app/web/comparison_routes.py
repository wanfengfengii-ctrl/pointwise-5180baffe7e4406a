import re
from secrets import token_hex

from app.comparison.models import (
    ComparisonError, ComparisonMode, RequestIdentity, comparison_mode_of, positive_id, screen_id_of,
)
from app.settlement.models import ScreenCompletionEvent
from app.settlement.validator import valid_reading
from app.web.workbench_view import render_home, render_screen_fragment, render_workbench

_READING_TEXT = re.compile(r'[+-]?[0-9]{1,19}')


def _reading_value(value, *, form):
    if form and isinstance(value, str):
        if _READING_TEXT.fullmatch(value.strip()) is None:
            raise ComparisonError('invalid_reading', '网页格位须为带正负号的十进制整数', 422)
        value = int(value.strip())
    if not valid_reading(value):
        raise ComparisonError('invalid_reading', '格位须为有效整数', 422)
    return value


class ComparisonRoutes:
    def __init__(self, catalog, sessions, settlement):
        self.catalog = catalog
        self.sessions = sessions
        self.settlement = settlement

    def get_home(self):
        return render_home(self.catalog.list_published())

    def get_workbench(self, comparison_id):
        return render_workbench(self.sessions.read_workbench(comparison_id))

    def get_screen(self, comparison_id, screen_id, *, feedback=None):
        screen_id_of(screen_id)
        workbench = self.sessions.read_workbench(comparison_id)
        slot = next(slot for slot in workbench.screens if slot.screen_id == screen_id)
        outcome = None
        if slot.request is None:
            request_id = token_hex(16)
        else:
            identity = slot.request.identity
            request_id = identity.request_id
            _, outcome = self.settlement.read_original_outcome(identity)
        return render_screen_fragment(workbench, slot, request_id, outcome, feedback)

    def post_create(self, payload):
        revision_id = positive_id(payload.get('revision_id'), 'revision_id')
        mode = comparison_mode_of(payload.get('mode'))
        return self.sessions.create_comparison(revision_id, mode).as_payload()

    def post_screen_request(self, comparison_id, payload, *, screen_id=None):
        identity = RequestIdentity.from_payload(payload, comparison_id, screen_id=screen_id)
        return self.sessions.accept_screen_request(identity).as_payload()

    def alignment_mode(self, comparison_id):
        return self.sessions.read_workbench(comparison_id).comparison.mode == ComparisonMode.ALIGNMENT

    def completion_event(self, comparison_id, payload, *, screen_id=None, alignment=False, form=False):
        identity = RequestIdentity.from_payload(payload, comparison_id, screen_id=screen_id)
        reading = None
        if alignment and payload.get('result') == 'completed':
            reading = _reading_value(payload.get('reading'), form=form)
        return ScreenCompletionEvent(identity, payload.get('result'), payload.get('failure'), reading)

    def record_completion(self, event):
        return self.settlement.record_screen_completion(event).as_payload()
