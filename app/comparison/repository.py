from app.comparison.models import (
    SCREEN_IDS, ClientRequest, Comparison, ComparisonMode, ComparisonStatus, RequestIdentity, ScreenSelection,
)


def _request(row):
    return ClientRequest(RequestIdentity(
        row['comparison_id'], row['revision_id'], row['screen_id'], row['specimen_id'], row['request_id'],
    ))


class ComparisonRepository:
    def insert_comparison(self, db, revision_id, mode=ComparisonMode.NORMAL):
        cursor = db.execute(
            'INSERT INTO comparisons(revision_id, status, mode) VALUES (?, ?, ?)',
            (revision_id, 'created', mode.value),
        )
        comparison_id = cursor.lastrowid
        db.executemany(
            'INSERT INTO screen_slots(comparison_id, screen_id) VALUES (?, ?)',
            [(comparison_id, screen) for screen in SCREEN_IDS],
        )
        return Comparison(comparison_id, revision_id, ComparisonStatus.CREATED, None, mode)

    def get_comparison(self, db, comparison_id):
        row = db.execute('SELECT * FROM comparisons WHERE id = ?', (comparison_id,)).fetchone()
        if row is None:
            return None
        return Comparison(
            row['id'], row['revision_id'], ComparisonStatus(row['status']), row['failure'],
            ComparisonMode(row['mode']),
        )

    def get_request(self, db, request_id):
        row = db.execute('SELECT * FROM client_requests WHERE request_id = ?', (request_id,)).fetchone()
        return _request(row) if row is not None else None

    def save_request(self, db, identity):
        db.execute(
            '''INSERT INTO client_requests(request_id, comparison_id, revision_id, screen_id, specimen_id)
               VALUES (?, ?, ?, ?, ?)''',
            (identity.request_id, identity.comparison_id, identity.revision_id, identity.screen_id, identity.specimen_id),
        )
        return ClientRequest(identity)

    def list_screen_selections(self, db, comparison_id):
        rows = db.execute(
            '''SELECT slot.screen_id, slot.comparison_id, request.request_id,
                      request.revision_id, request.specimen_id
               FROM screen_slots slot LEFT JOIN client_requests request
                 ON request.comparison_id = slot.comparison_id AND request.screen_id = slot.screen_id
               WHERE slot.comparison_id = ? ORDER BY slot.screen_id''',
            (comparison_id,),
        )
        return tuple(
            ScreenSelection(row['screen_id'], _request(row) if row['request_id'] is not None else None)
            for row in rows
        )

    def set_comparison_status(self, db, comparison_id, expected, status, failure=None):
        cursor = db.execute(
            'UPDATE comparisons SET status = ?, failure = ? WHERE id = ? AND status = ?',
            (status.value, failure, comparison_id, expected.value),
        )
        return cursor.rowcount == 1
