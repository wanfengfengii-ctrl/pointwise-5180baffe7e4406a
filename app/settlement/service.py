from contextlib import closing

from app.comparison.models import ComparisonMode, ComparisonStatus
from app.runtime.database import open_database, read_transaction, write_transaction
from app.settlement.models import RequestOutcome, ScreenSubmission, SettlementStatus
from app.settlement.validator import (
    SettlementValidationError, assemble_completion, valid_reading, validate_completion_event,
    verify_request_identity,
)


class SettlementService:
    def __init__(self, database, sessions, catalog, repository, clock, save_formal):
        self.database = database
        self.sessions = sessions
        self.catalog = catalog
        self.repository = repository
        self.clock = clock
        self.save_formal = save_formal

    def record_screen_completion(self, event):
        with closing(open_database(self.database)) as db, write_transaction(db):
            original = self.sessions.read_request(db, event.identity.request_id)
            identity = original.identity
            comparison = self.sessions.require_comparison(db, identity.comparison_id)
            specimen = self.catalog.read_published_specimen(identity.revision_id, identity.specimen_id, db=db)
            validate_completion_event(event, original, comparison, specimen)

            previous = self.repository.get_request_outcome(db, identity)
            if previous is not None:
                if comparison.mode == ComparisonMode.ALIGNMENT and event.result == 'completed':
                    # Replays of the same reading return the first outcome; a
                    # different valid reading for the same request is a conflict.
                    if not valid_reading(event.reading) or event.reading != previous.reading:
                        raise SettlementValidationError('reading_conflict', '同一请求已保存不同的格位读数', 409)
                    return previous
                if previous.failure != event.failure:
                    raise SettlementValidationError('outcome_conflict', '原完成请求已经保存不同的结局')
                return previous
            if comparison.status != ComparisonStatus.IN_PROGRESS:
                raise SettlementValidationError('comparison_closed', '该场次已结束')

            if event.result == 'failed':
                self.sessions.mark_aborted(db, comparison.id, event.failure)
                outcome = RequestOutcome(identity, SettlementStatus.FAILED, failure=event.failure)
            else:
                reading = event.reading if comparison.mode == ComparisonMode.ALIGNMENT else None
                outcome = self._record_valid_screen(db, comparison, identity, reading)
            self.repository.save_request_outcome(db, outcome)
            return outcome

    def _record_valid_screen(self, db, comparison, identity, reading=None):
        existing = self.repository.list_submissions(db, comparison.id)
        if any(entry.identity.screen_id == identity.screen_id for entry in existing):
            raise SettlementValidationError('screen_already_complete', '该屏已有完成证据')
        submission = ScreenSubmission(identity, len(existing) + 1, self.clock.now(), reading)
        self.repository.insert_submission(db, submission)
        if not existing:
            return RequestOutcome(identity, SettlementStatus.PARTIAL, submission.sequence, reading=reading)

        accepted = {}
        specimens = {}
        for entry in (*existing, submission):
            entry_identity = entry.identity
            accepted[entry_identity.screen_id] = self.sessions.read_request(db, entry_identity.request_id)
            specimens[entry_identity.specimen_id] = self.catalog.read_published_specimen(
                comparison.revision_id, entry_identity.specimen_id, db=db,
            )
        completion = assemble_completion(comparison, (*existing, submission), accepted, specimens)
        completion_id = self.repository.insert_completion(db, completion)
        self.sessions.mark_submitted(db, comparison.id)
        self.save_formal(db, completion_id, completion)
        return RequestOutcome(identity, SettlementStatus.COMPLETE, submission.sequence, completion_id,
                              reading=reading)

    def read_comparison_status(self, comparison_id, *, db):
        return self.sessions.require_comparison(db, comparison_id)

    def read_original_outcome(self, identity, *, db=None):
        if db is None:
            with closing(open_database(self.database)) as connection, read_transaction(connection):
                return self.read_original_outcome(identity, db=connection)
        original = self.sessions.read_request(db, identity.request_id)
        verify_request_identity(identity, original)
        comparison = self.read_comparison_status(identity.comparison_id, db=db)
        if identity.revision_id != comparison.revision_id:
            raise SettlementValidationError('revision_conflict', '原请求与场次修订无法核对')
        return comparison, self.repository.get_request_outcome(db, original.identity)
