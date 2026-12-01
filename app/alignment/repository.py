import json
from dataclasses import dataclass

from app.comparison.models import ComparisonMode


@dataclass(frozen=True)
class EvidenceRow:
    measurement_id: int
    activated_at: str


@dataclass(frozen=True)
class SheetRow:
    sheet_id: int
    revision_id: int
    from_specimen_id: str
    to_specimen_id: str
    delta: int
    policy: str
    original_basis: tuple[int, ...]
    created_at: str


def _sheet(row):
    return SheetRow(
        row['id'], row['revision_id'], row['from_specimen_id'], row['to_specimen_id'],
        row['delta'], row['policy'], tuple(json.loads(row['original_basis_json'])), row['created_at'],
    )


class AlignmentRepository:
    def list_evidence(self, db, revision_id):
        rows = db.execute(
            'SELECT measurement_id, activated_at FROM alignment_evidence WHERE revision_id = ? '
            'ORDER BY measurement_id', (revision_id,),
        )
        return tuple(EvidenceRow(row['measurement_id'], row['activated_at']) for row in rows)

    def is_active(self, db, revision_id, measurement_id):
        row = db.execute(
            'SELECT 1 FROM alignment_evidence WHERE revision_id = ? AND measurement_id = ?',
            (revision_id, measurement_id),
        ).fetchone()
        return row is not None

    def insert_evidence(self, db, revision_id, measurement_id, activated_at):
        db.execute(
            'INSERT INTO alignment_evidence(revision_id, measurement_id, activated_at) VALUES (?, ?, ?)',
            (revision_id, measurement_id, activated_at),
        )

    def delete_evidence(self, db, revision_id, measurement_id):
        cursor = db.execute(
            'DELETE FROM alignment_evidence WHERE revision_id = ? AND measurement_id = ?',
            (revision_id, measurement_id),
        )
        return cursor.rowcount == 1

    def get_sheet(self, db, revision_id):
        row = db.execute('SELECT * FROM alignment_sheets WHERE revision_id = ?', (revision_id,)).fetchone()
        return _sheet(row) if row is not None else None

    def get_sheet_by_id(self, db, sheet_id):
        row = db.execute('SELECT * FROM alignment_sheets WHERE id = ?', (sheet_id,)).fetchone()
        return _sheet(row) if row is not None else None

    def insert_sheet(self, db, revision_id, from_id, to_id, delta, policy, basis, created_at):
        cursor = db.execute(
            '''INSERT INTO alignment_sheets
               (revision_id, from_specimen_id, to_specimen_id, delta, policy, original_basis_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (revision_id, from_id, to_id, delta, policy, json.dumps(list(basis)), created_at),
        )
        return self.get_sheet_by_id(db, cursor.lastrowid)

    def alignment_measurement_ids(self, db, revision_id):
        rows = db.execute(
            'SELECT comparison_id FROM completions WHERE revision_id = ? AND mode = ? '
            'ORDER BY comparison_id', (revision_id, ComparisonMode.ALIGNMENT.value),
        )
        return [row['comparison_id'] for row in rows]

    def comparison_status(self, db, comparison_id):
        row = db.execute('SELECT status FROM comparisons WHERE id = ?', (comparison_id,)).fetchone()
        return row['status'] if row is not None else None
