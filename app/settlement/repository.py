import json

from app.catalog.models import SourceSnapshot
from app.comparison.models import ComparisonMode, RequestIdentity
from app.settlement.models import (
    ComparisonCompletion, RequestOutcome, ScreenFact, ScreenSubmission, SettlementStatus,
)


class SettlementRepository:
    def get_request_outcome(self, db, identity):
        row = db.execute('SELECT * FROM request_outcomes WHERE request_id = ?', (identity.request_id,)).fetchone()
        if row is None:
            return None
        return RequestOutcome(
            identity, SettlementStatus(row['status']), row['sequence'], row['completion_id'], row['failure'],
            row['reading'],
        )

    def save_request_outcome(self, db, outcome):
        db.execute(
            '''INSERT INTO request_outcomes(request_id, status, sequence, completion_id, failure, reading)
               VALUES (?, ?, ?, ?, ?, ?)''',
            (outcome.identity.request_id, outcome.status.value, outcome.completion_sequence,
             outcome.completion_id, outcome.failure, outcome.reading),
        )

    def list_submissions(self, db, comparison_id):
        rows = db.execute(
            'SELECT * FROM screen_submissions WHERE comparison_id = ? ORDER BY sequence', (comparison_id,),
        )
        return tuple(
            ScreenSubmission(
                RequestIdentity(row['comparison_id'], row['revision_id'], row['screen_id'],
                                row['specimen_id'], row['request_id']),
                row['sequence'], row['completed_at'],
                row['reading'] if 'reading' in row.keys() else None,
            )
            for row in rows
        )

    def insert_submission(self, db, submission):
        identity = submission.identity
        db.execute(
            '''INSERT INTO screen_submissions
               (comparison_id, revision_id, screen_id, specimen_id, request_id, sequence, completed_at, reading)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (identity.comparison_id, identity.revision_id, identity.screen_id, identity.specimen_id,
             identity.request_id, submission.sequence, submission.completed_at, submission.reading),
        )

    def insert_completion(self, db, completion):
        cursor = db.execute(
            'INSERT INTO completions(comparison_id, revision_id, mode, screens_json) VALUES (?, ?, ?, ?)',
            (completion.comparison_id, completion.revision_id, completion.mode.value,
             json.dumps(completion.as_payload()['screens'], ensure_ascii=False)),
        )
        return cursor.lastrowid

    def get_completion_by_id(self, db, completion_id):
        row = db.execute('SELECT * FROM completions WHERE id = ?', (completion_id,)).fetchone()
        if row is None:
            return None
        try:
            facts = []
            for screen in json.loads(row['screens_json']):
                fields = dict(screen)
                fields['source'] = SourceSnapshot(**fields['source'])
                fields.setdefault('reading', None)
                facts.append(ScreenFact(**fields))
            mode = ComparisonMode(row['mode']) if 'mode' in row.keys() else ComparisonMode.NORMAL
            completion = ComparisonCompletion(row['comparison_id'], row['revision_id'], tuple(facts), mode)
            return completion if completion.is_complete() else None
        except (KeyError, TypeError, ValueError):
            return None

    def find_completion(self, db, comparison_id):
        row = db.execute('SELECT * FROM completions WHERE comparison_id = ?', (comparison_id,)).fetchone()
        return self.get_completion_by_id(db, row['id']) if row is not None else None
