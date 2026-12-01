from secrets import token_hex

from app.comparison.models import RequestIdentity, positive_id, screen_id_of
from app.settlement.models import ScreenCompletionEvent
from app.web.workbench_view import render_home, render_screen_fragment, render_workbench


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
        return self.sessions.create_comparison(revision_id).as_payload()

    def post_screen_request(self, comparison_id, payload, *, screen_id=None):
        identity = RequestIdentity.from_payload(payload, comparison_id, screen_id=screen_id)
        return self.sessions.accept_screen_request(identity).as_payload()

    def completion_event(self, comparison_id, payload, *, screen_id=None):
        identity = RequestIdentity.from_payload(payload, comparison_id, screen_id=screen_id)
        return ScreenCompletionEvent(identity, payload.get('result'), payload.get('failure'))

    def record_completion(self, event):
        return self.settlement.record_screen_completion(event).as_payload()
