from dataclasses import dataclass
from enum import StrEnum


class ResultStatus(StrEnum):
    PENDING = 'pending'
    PUBLISHED = 'published'
    FAILED = 'failed'
    NOT_FOUND = 'not_found'
    RETRYABLE = 'retryable'


@dataclass(frozen=True)
class PublishedResult:
    comparison_id: int
    completion_id: int
    receipt_id: str


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    comparison_id: int
    issued_at: str

    def as_payload(self):
        return {
            'receipt_id': self.receipt_id,
            'comparison_id': self.comparison_id,
            'issued_at': self.issued_at,
        }


@dataclass(frozen=True)
class RetrievalEvent:
    receipt_id: str
    request_id: str
    retrieved_at: str
