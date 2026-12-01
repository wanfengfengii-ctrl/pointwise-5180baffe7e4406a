from contextlib import closing

from app.comparison.models import ComparisonStatus
from app.results.models import PublishedResult, Receipt, ResultStatus, RetrievalEvent
from app.runtime.database import open_database, write_transaction
from app.settlement.validator import SettlementValidationError


class ReceiptService:
    def __init__(self, database, repository, query, settlement, clock):
        self.database = database
        self.repository = repository
        self.query = query
        self.settlement = settlement
        self.clock = clock

    def store_formal_result(self, db, completion_id, completion):
        if not completion.is_complete():
            raise SettlementValidationError('incomplete_evidence', '完整结算才可保存正式回执')
        comparison_id = completion.comparison_id
        receipt = Receipt(f'K{comparison_id}-receipt', comparison_id, self.clock.now())
        self.repository.save_receipt(db, receipt)
        self.repository.save_published_result(db, PublishedResult(comparison_id, completion_id, receipt.receipt_id))

    def reopen(self, identity):
        with closing(open_database(self.database)) as db, write_transaction(db):
            comparison, original = self.settlement.read_original_outcome(identity, db=db)
            recovery = {
                'status': ResultStatus.RETRYABLE.value,
                'identity': identity.as_payload(),
                'outcome': original.as_payload() if original is not None else None,
            }
            if comparison.status == ComparisonStatus.ABORTED:
                return {**recovery, 'status': ResultStatus.FAILED.value, 'failure': comparison.failure}

            result = self.query.get_public_result(comparison.id, db=db)
            if result['status'] != ResultStatus.PUBLISHED:
                return recovery
            reference = self.repository.find_published_result(db, comparison.id)
            receipt = self.repository.get_receipt(db, reference.receipt_id)
            event = RetrievalEvent(receipt.receipt_id, identity.request_id, self.clock.now())
            self.repository.record_retrieval(db, event)
            return {'status': ResultStatus.PUBLISHED.value, 'result': result, 'receipt': receipt.as_payload()}
