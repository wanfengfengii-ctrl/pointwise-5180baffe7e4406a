from dataclasses import asdict, dataclass
from enum import StrEnum


class RevisionStatus(StrEnum):
    DRAFT = 'draft'
    PUBLISHED = 'published'


@dataclass(frozen=True)
class SourceSnapshot:
    id: str
    reference: str


@dataclass(frozen=True)
class SpecimenSnapshot:
    id: str
    name: str
    value: str | None
    source: SourceSnapshot


@dataclass(frozen=True)
class Revision:
    id: int
    title: str
    status: RevisionStatus
    specimens: tuple[SpecimenSnapshot, ...]

    def as_payload(self):
        return {
            'revision_id': self.id,
            'title': self.title,
            'status': self.status.value,
            'specimens': [asdict(specimen) for specimen in self.specimens],
        }
