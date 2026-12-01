from dataclasses import asdict, dataclass
from enum import StrEnum

from app.catalog.models import SourceSnapshot
from app.comparison.models import SCREEN_IDS, RequestIdentity


class SettlementStatus(StrEnum):
    PARTIAL = 'partial'
    COMPLETE = 'complete'
    FAILED = 'failed'


@dataclass(frozen=True)
class ScreenCompletionEvent:
    identity: RequestIdentity
    result: str
    failure: str | None = None


@dataclass(frozen=True)
class ScreenSubmission:
    identity: RequestIdentity
    sequence: int
    completed_at: str


@dataclass(frozen=True)
class ScreenFact:
    screen_id: str
    specimen_id: str
    name: str
    value: str | None
    source: SourceSnapshot
    completion_sequence: int
    completed_at: str

    def has_evidence(self):
        fields = (self.specimen_id, self.name, self.source.id, self.source.reference, self.completed_at)
        return all(isinstance(field, str) and field.strip() for field in fields)


@dataclass(frozen=True)
class ComparisonCompletion:
    comparison_id: int
    revision_id: int
    screens: tuple[ScreenFact, ...]

    def is_complete(self):
        return (
            len(self.screens) == len(SCREEN_IDS)
            and {fact.screen_id for fact in self.screens} == set(SCREEN_IDS)
            and tuple(fact.completion_sequence for fact in self.screens) == (1, 2)
            and len({fact.specimen_id for fact in self.screens}) == len(SCREEN_IDS)
            and all(fact.has_evidence() for fact in self.screens)
        )

    def as_payload(self):
        return {
            'comparison_id': self.comparison_id,
            'revision_id': self.revision_id,
            'screens': [asdict(fact) for fact in self.screens],
        }


@dataclass(frozen=True)
class RequestOutcome:
    identity: RequestIdentity
    status: SettlementStatus
    completion_sequence: int | None = None
    completion_id: int | None = None
    failure: str | None = None

    def as_payload(self):
        payload = {'status': self.status.value, 'identity': self.identity.as_payload()}
        if self.completion_sequence is not None:
            payload['completion_sequence'] = self.completion_sequence
        if self.completion_id is not None:
            payload['completion_id'] = self.completion_id
        if self.failure is not None:
            payload['failure'] = self.failure
        return payload
