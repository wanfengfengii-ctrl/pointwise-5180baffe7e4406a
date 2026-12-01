from app.catalog.models import Revision, RevisionStatus, SourceSnapshot, SpecimenSnapshot


def _specimen(row):
    return SpecimenSnapshot(
        row['specimen_id'], row['name'], row['display_value'],
        SourceSnapshot(row['source_id'], row['source_reference']),
    )


class CatalogRepository:
    def save_draft(self, db, title, specimens):
        cursor = db.execute('INSERT INTO revisions(title, status) VALUES (?, ?)', (title, 'draft'))
        revision_id = cursor.lastrowid
        db.executemany(
            '''INSERT INTO specimens
               (revision_id, specimen_id, ordinal, name, display_value, source_id, source_reference)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            [
                (revision_id, item.id, ordinal, item.name, item.value, item.source.id, item.source.reference)
                for ordinal, item in enumerate(specimens, 1)
            ],
        )
        return Revision(revision_id, title, RevisionStatus.DRAFT, specimens)

    def get_revision(self, db, revision_id):
        row = db.execute('SELECT * FROM revisions WHERE id = ?', (revision_id,)).fetchone()
        if row is None:
            return None
        specimens = db.execute(
            'SELECT * FROM specimens WHERE revision_id = ? ORDER BY ordinal', (revision_id,),
        )
        return Revision(row['id'], row['title'], RevisionStatus(row['status']), tuple(map(_specimen, specimens)))

    def mark_published(self, db, revision_id):
        cursor = db.execute(
            "UPDATE revisions SET status = 'published' WHERE id = ? AND status = 'draft'",
            (revision_id,),
        )
        return cursor.rowcount == 1

    def get_published_specimen(self, db, revision_id, specimen_id):
        row = db.execute(
            '''SELECT s.* FROM specimens s JOIN revisions r ON r.id = s.revision_id
               WHERE r.status = 'published' AND s.revision_id = ? AND s.specimen_id = ?''',
            (revision_id, specimen_id),
        ).fetchone()
        return _specimen(row) if row is not None else None

    def list_published(self, db):
        rows = db.execute("SELECT id, title FROM revisions WHERE status = 'published' ORDER BY id DESC")
        return [dict(row) for row in rows]
