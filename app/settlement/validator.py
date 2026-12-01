from app.comparison.models import SCREEN_IDS
from app.settlement.models import ComparisonCompletion, ScreenFact


class SettlementValidationError(ValueError):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code = code
        self.status = status


def verify_request_identity(identity, original):
    if identity != original.identity:
        raise SettlementValidationError('request_conflict', '事件身份与原受理参数不同')


def validate_completion_event(event, original, comparison, specimen):
    verify_request_identity(event.identity, original)
    if (
        event.identity.comparison_id != comparison.id
        or event.identity.revision_id != comparison.revision_id
        or event.identity.screen_id not in SCREEN_IDS
        or event.identity.specimen_id != specimen.id
    ):
        raise SettlementValidationError('completion_conflict', '完成事件不属于该场次的固定目录和屏位')
    if event.result == 'completed' and event.failure is None:
        return
    if event.result == 'failed' and event.failure in ('screen_unavailable', 'specimen_unavailable'):
        return
    raise SettlementValidationError('invalid_completion', '实际完成或确认失败字段无效', 422)


def assemble_completion(comparison, submissions, accepted, specimens):
    facts = []
    for submission in sorted(submissions, key=lambda item: item.sequence):
        identity = submission.identity
        original = accepted.get(identity.screen_id)
        specimen = specimens.get(identity.specimen_id)
        if (
            original is None or original.identity != identity or specimen is None
            or identity.comparison_id != comparison.id or identity.revision_id != comparison.revision_id
        ):
            raise SettlementValidationError('evidence_conflict', '完成记录与原屏位选择无法核对')
        facts.append(ScreenFact(
            identity.screen_id, specimen.id, specimen.name, specimen.value,
            specimen.source, submission.sequence, submission.completed_at,
        ))
    completion = ComparisonCompletion(comparison.id, comparison.revision_id, tuple(facts))
    if not completion.is_complete():
        raise SettlementValidationError('incomplete_evidence', '仅完整的两屏证据可结算')
    return completion
