import re
from dataclasses import asdict, dataclass
from enum import StrEnum

from app.catalog.models import Revision


SCREEN_IDS = ('left', 'right')
_IDENTIFIER = re.compile(r'[A-Za-z0-9_.-]{1,80}')


class ComparisonError(ValueError):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def positive_id(value, field):
    if type(value) is int and 0 < value <= 2**63 - 1:
        return value
    raise ComparisonError('invalid_number', f'{field}须为有效正整数')


def screen_id_of(value):
    if value not in SCREEN_IDS:
        raise ComparisonError('invalid_screen', '请选择左屏或右屏')
    return value


def _identifier(value, field):
    if isinstance(value, str) and _IDENTIFIER.fullmatch(value):
        return value
    raise ComparisonError('invalid_identifier', f'{field}格式无效')


class ComparisonStatus(StrEnum):
    CREATED = 'created'
    IN_PROGRESS = 'in_progress'
    SUBMITTED = 'submitted'
    ABORTED = 'aborted'


class ComparisonMode(StrEnum):
    NORMAL = 'normal'
    ALIGNMENT = 'alignment'


def comparison_mode_of(value):
    if value is None:
        return ComparisonMode.NORMAL
    try:
        return ComparisonMode(value)
    except ValueError:
        raise ComparisonError('invalid_mode', '请选择普通或对齐比对模式') from None


@dataclass(frozen=True)
class Comparison:
    id: int
    revision_id: int
    status: ComparisonStatus
    failure: str | None = None
    mode: ComparisonMode = ComparisonMode.NORMAL


@dataclass(frozen=True)
class RequestIdentity:
    comparison_id: int
    revision_id: int
    screen_id: str
    specimen_id: str
    request_id: str

    @classmethod
    def from_payload(cls, payload, comparison_id, *, screen_id=None):
        submitted_id = positive_id(payload.get('comparison_id', comparison_id), 'comparison_id')
        if submitted_id != comparison_id:
            raise ComparisonError('comparison_conflict', '表单与目标比对号不一致', 409)
        submitted_screen = screen_id_of(payload.get('screen_id'))
        if screen_id is not None and submitted_screen != screen_id:
            raise ComparisonError('screen_conflict', '表单与目标屏位不一致', 409)
        return cls(
            submitted_id,
            positive_id(payload.get('revision_id'), 'revision_id'),
            submitted_screen,
            _identifier(payload.get('specimen_id'), 'specimen_id'),
            _identifier(payload.get('request_id'), 'request_id'),
        )

    def as_payload(self):
        return asdict(self)


@dataclass(frozen=True)
class ClientRequest:
    identity: RequestIdentity

    def as_payload(self):
        return {'status': 'accepted', 'identity': self.identity.as_payload()}


@dataclass(frozen=True)
class ScreenSelection:
    screen_id: str
    request: ClientRequest | None


@dataclass(frozen=True)
class Workbench:
    comparison: Comparison
    revision: Revision
    screens: tuple[ScreenSelection, ...]

    def as_payload(self):
        comparison = self.comparison
        payload = {
            'comparison_id': comparison.id,
            'revision_id': comparison.revision_id,
            'status': comparison.status.value,
            'screens': [
                {
                    'screen_id': slot.screen_id,
                    'selection': slot.request.identity.as_payload() if slot.request else None,
                }
                for slot in self.screens
            ],
            'workbench_url': f'/workbench/{comparison.id}',
            'public_url': f'/results/{comparison.id}',
        }
        if comparison.mode == ComparisonMode.ALIGNMENT:
            payload['mode'] = comparison.mode.value
        return payload
