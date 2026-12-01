from contextlib import closing

from app.comparison.models import ComparisonError, ComparisonMode, ComparisonStatus, Workbench
from app.runtime.database import open_database, read_transaction, write_transaction


class ComparisonSessionService:
    def __init__(self, database, repository, catalog, *, creation_open=True):
        self.database = database
        self.repository = repository
        self.catalog = catalog
        self.creation_open = creation_open

    def create_comparison(self, revision_id, mode=ComparisonMode.NORMAL):
        with closing(open_database(self.database)) as db, write_transaction(db):
            if not self.creation_open:
                raise ComparisonError('workbench_closed', '场次创建入口已关闭', 409)
            revision = self.catalog.read_published_revision(revision_id, db=db)
            comparison = self.repository.insert_comparison(db, revision_id, mode)
            return Workbench(comparison, revision, self.repository.list_screen_selections(db, comparison.id))

    def accept_screen_request(self, identity):
        with closing(open_database(self.database)) as db, write_transaction(db):
            original = self.repository.get_request(db, identity.request_id)
            if original is not None:
                if original.identity != identity:
                    raise ComparisonError('request_conflict', '原请求号已绑定其他参数', 409)
                return original

            comparison = self.require_comparison(db, identity.comparison_id)
            if comparison.revision_id != identity.revision_id:
                raise ComparisonError('revision_conflict', '请求修订与场次修订不同', 409)
            if comparison.status not in (ComparisonStatus.CREATED, ComparisonStatus.IN_PROGRESS):
                raise ComparisonError('comparison_closed', '该场次已结束', 409)
            self.catalog.read_published_specimen(identity.revision_id, identity.specimen_id, db=db)

            for slot in self.repository.list_screen_selections(db, comparison.id):
                if slot.request is None:
                    continue
                if slot.screen_id == identity.screen_id:
                    raise ComparisonError('screen_occupied', '该屏已有受理选择', 409)
                if slot.request.identity.specimen_id == identity.specimen_id:
                    raise ComparisonError('specimen_already_selected', '请为两屏选择不同标本', 409)

            request = self.repository.save_request(db, identity)
            if comparison.status == ComparisonStatus.CREATED:
                self._transition(db, comparison.id, ComparisonStatus.CREATED, ComparisonStatus.IN_PROGRESS)
            return request

    def read_workbench(self, comparison_id):
        with closing(open_database(self.database)) as db, read_transaction(db):
            comparison = self.require_comparison(db, comparison_id)
            revision = self.catalog.read_published_revision(comparison.revision_id, db=db)
            screens = self.repository.list_screen_selections(db, comparison_id)
            return Workbench(comparison, revision, screens)

    def read_request(self, db, request_id):
        request = self.repository.get_request(db, request_id)
        if request is None:
            raise ComparisonError('unknown_request', '没有该受理请求', 404)
        return request

    def require_comparison(self, db, comparison_id):
        comparison = self.repository.get_comparison(db, comparison_id)
        if comparison is None:
            raise ComparisonError('unknown_comparison', '没有该比对场次', 404)
        return comparison

    def mark_submitted(self, db, comparison_id):
        self._transition(db, comparison_id, ComparisonStatus.IN_PROGRESS, ComparisonStatus.SUBMITTED)

    def mark_aborted(self, db, comparison_id, failure):
        self._transition(db, comparison_id, ComparisonStatus.IN_PROGRESS, ComparisonStatus.ABORTED, failure)

    def _transition(self, db, comparison_id, expected, status, failure=None):
        if not self.repository.set_comparison_status(db, comparison_id, expected, status, failure):
            raise ComparisonError('state_conflict', '场次状态已改变，请按原号核对', 409)
