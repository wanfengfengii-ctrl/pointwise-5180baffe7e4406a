from dataclasses import asdict, dataclass
from enum import StrEnum

from app.catalog.models import SourceSnapshot
from app.comparison.models import SCREEN_IDS, ComparisonMode, RequestIdentity


class SettlementStatus(StrEnum):
    PARTIAL = 'partial'
    COMPLETE = 'complete'
    FAILED = 'failed'


@dataclass(frozen=True)
class ScreenCompletionEvent:
    identity: RequestIdentity
    result: str
    failure: str | None = None
    reading: int | None = None


@dataclass(frozen=True)
class ScreenSubmission:
    identity: RequestIdentity
    sequence: int
    completed_at: str
    reading: int | None = None


@dataclass(frozen=True)
class ScreenFact:
    screen_id: str
    specimen_id: str
    name: str
    value: str | None
    source: SourceSnapshot
    completion_sequence: int
    completed_at: str
    reading: int | None = None

    def has_evidence(self):
        fields = (self.specimen_id, self.name, self.source.id, self.source.reference, self.completed_at)
        return all(isinstance(field, str) and field.strip() for field in fields)


@dataclass(frozen=True)
class ComparisonCompletion:
    comparison_id: int
    revision_id: int
    screens: tuple[ScreenFact, ...]
    mode: ComparisonMode = ComparisonMode.NORMAL

    def is_complete(self):
        if not (
            len(self.screens) == len(SCREEN_IDS)
            and {fact.screen_id for fact in self.screens} == set(SCREEN_IDS)
            and tuple(fact.completion_sequence for fact in self.screens) == (1, 2)
            and len({fact.specimen_id for fact in self.screens}) == len(SCREEN_IDS)
            and all(fact.has_evidence() for fact in self.screens)
        ):
            return False
        if self.mode == ComparisonMode.ALIGNMENT:
            return all(isinstance(fact.reading, int) and not isinstance(fact.reading, bool)
                       for fact in self.screens)
        return True

    def directed_delta(self):
        readings = {fact.screen_id: fact.reading for fact in self.screens}
        if readings.get('left') is None or readings.get('right') is None:
            return None
        return readings['right'] - readings['left']

    def as_payload(self):
        alignment = self.mode == ComparisonMode.ALIGNMENT
        screens = []
        for fact in self.screens:
            fields = asdict(fact)
            if not alignment:
                fields.pop('reading', None)
            screens.append(fields)
        payload = {
            'comparison_id': self.comparison_id,
            'revision_id': self.revision_id,
            'screens': screens,
        }
        if alignment:
            payload['measurement'] = {'delta': self.directed_delta()}
        return payload


@dataclass(frozen=True)
class RequestOutcome:
    identity: RequestIdentity
    status: SettlementStatus
    completion_sequence: int | None = None
    completion_id: int | None = None
    failure: str | None = None
    reading: int | None = None

    def as_payload(self):
        payload = {'status': self.status.value, 'identity': self.identity.as_payload()}
        if self.completion_sequence is not None:
            payload['completion_sequence'] = self.completion_sequence
        if self.completion_id is not None:
            payload['completion_id'] = self.completion_id
        if self.failure is not None:
            payload['failure'] = self.failure
        return payload
