from contextlib import closing
from dataclasses import replace

from app.catalog.models import RevisionStatus
from app.catalog.validation import CatalogValidationError, validate_draft, validate_publishable_revision
from app.runtime.database import open_database, read_transaction, write_transaction


class CatalogService:
    def __init__(self, database, repository):
        self.database = database
        self.repository = repository

    def create_draft(self, payload):
        title, specimens = validate_draft(payload)
        with closing(open_database(self.database)) as db, write_transaction(db):
            return self.repository.save_draft(db, title, specimens)

    def publish_revision(self, revision_id):
        with closing(open_database(self.database)) as db, write_transaction(db):
            revision = self.repository.get_revision(db, revision_id)
            if revision is None:
                raise CatalogValidationError('unknown_revision', '没有该修订', 404)
            validate_publishable_revision(revision)
            if not self.repository.mark_published(db, revision_id):
                raise CatalogValidationError('publish_conflict', '修订已不处于草稿状态', 409)
            return replace(revision, status=RevisionStatus.PUBLISHED)

    def read_published_revision(self, revision_id, *, db=None):
        if db is None:
            with closing(open_database(self.database)) as connection, read_transaction(connection):
                return self.read_published_revision(revision_id, db=connection)
        revision = self.repository.get_revision(db, revision_id)
        if revision is None or revision.status != RevisionStatus.PUBLISHED:
            raise CatalogValidationError('revision_unavailable', '目录修订未发布或不存在', 404)
        return revision

    def read_published_specimen(self, revision_id, specimen_id, *, db):
        specimen = self.repository.get_published_specimen(db, revision_id, specimen_id)
        if specimen is None:
            raise CatalogValidationError('specimen_unavailable', '指定标本不属于该发布目录', 404)
        return specimen

    def list_published(self):
        with closing(open_database(self.database)) as db:
            return self.repository.list_published(db)
