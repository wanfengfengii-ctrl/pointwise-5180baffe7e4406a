from contextlib import closing

from app.comparison.models import ComparisonError, ComparisonStatus
from app.results.models import ResultStatus
from app.runtime.database import open_database, read_transaction


class ResultQueryService:
    def __init__(self, database, repository, settlement_repository, settlement):
        self.database = database
        self.repository = repository
        self.settlement_repository = settlement_repository
        self.settlement = settlement

    def get_public_result(self, comparison_id, *, db=None):
        if db is None:
            with closing(open_database(self.database)) as connection, read_transaction(connection):
                return self.get_public_result(comparison_id, db=connection)
        try:
            comparison = self.settlement.read_comparison_status(comparison_id, db=db)
        except ComparisonError as error:
            if error.code != 'unknown_comparison':
                raise
            return {'status': ResultStatus.NOT_FOUND.value, 'comparison_id': comparison_id}
        if comparison.status == ComparisonStatus.ABORTED:
            return {'status': ResultStatus.FAILED.value, 'comparison_id': comparison_id, 'failure': comparison.failure}

        pending = {'status': ResultStatus.PENDING.value, 'comparison_id': comparison_id}
        if comparison.status != ComparisonStatus.SUBMITTED:
            return pending
        published = self.repository.find_published_result(db, comparison_id)
        if published is None:
            return pending
        completion = self.settlement_repository.get_completion_by_id(db, published.completion_id)
        receipt = self.repository.get_receipt(db, published.receipt_id)
        if (
            completion is None or receipt is None or published.comparison_id != comparison_id
            or receipt.comparison_id != comparison_id or completion.comparison_id != comparison_id
            or completion.revision_id != comparison.revision_id
        ):
            return pending
        return {'status': ResultStatus.PUBLISHED.value, **completion.as_payload()}
