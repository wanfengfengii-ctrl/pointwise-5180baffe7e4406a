import base64
import json
from dataclasses import dataclass


class AlignmentError(ValueError):
    def __init__(self, code, message, status=409, extra=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.extra = extra or {}


POLICY = 'fixed'
POLICY_LABELS = {
    'fixed': '固定：领单时所用的全部原据须保持在用',
    'equivalent': '等值：两端及格差不变，可凭同值现用链换据',
}


@dataclass(frozen=True)
class Measurement:
    measurement_id: int
    revision_id: int
    left_specimen_id: str
    right_specimen_id: str
    delta: int


@dataclass(frozen=True)
class AlignmentSheet:
    sheet_id: int
    revision_id: int
    from_specimen_id: str
    to_specimen_id: str
    delta: int
    policy: str
    original_basis: tuple[int, ...]
    current_basis: tuple[int, ...]
    created_at: str

    def as_payload(self):
        return {
            'sheet_id': self.sheet_id,
            'revision_id': self.revision_id,
            'from_specimen_id': self.from_specimen_id,
            'to_specimen_id': self.to_specimen_id,
            'delta': self.delta,
            'policy': self.policy,
            'original_basis': list(self.original_basis),
            'current_basis': list(self.current_basis),
        }


def encode_token(revision_id, from_id, to_id, delta, basis):
    document = {
        'revision_id': revision_id, 'from': from_id, 'to': to_id,
        'delta': delta, 'basis': list(basis),
    }
    text = json.dumps(document, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(text).decode('ascii')


def decode_token(token):
    if not isinstance(token, str) or not token or len(token) > 4096:
        raise AlignmentError('invalid_basis_token', '练习单须引用一次有效的预览', 422)
    try:
        document = json.loads(base64.urlsafe_b64decode(token.encode('ascii')).decode('utf-8'))
    except (ValueError, UnicodeError, TypeError):
        raise AlignmentError('invalid_basis_token', '预览凭据格式无效', 422) from None
    if not isinstance(document, dict):
        raise AlignmentError('invalid_basis_token', '预览凭据格式无效', 422)
    fields = {'revision_id', 'from', 'to', 'delta', 'basis'}
    if set(document) != fields or not isinstance(document['basis'], list):
        raise AlignmentError('invalid_basis_token', '预览凭据字段无效', 422)
    if not all(type(item) is int and 0 < item <= 2**63 - 1 for item in document['basis']):
        raise AlignmentError('invalid_basis_token', '预览凭据中的依据号无效', 422)
    if type(document['delta']) is not int or not isinstance(document['from'], str) \
            or not isinstance(document['to'], str) or type(document['revision_id']) is not int:
        raise AlignmentError('invalid_basis_token', '预览凭据字段无效', 422)
    return document
