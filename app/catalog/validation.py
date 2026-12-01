import re

from app.catalog.models import Revision, RevisionStatus, SourceSnapshot, SpecimenSnapshot


class CatalogValidationError(ValueError):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


_SPECIMEN_ID = re.compile(r'[A-Za-z0-9_.-]{1,80}')


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise CatalogValidationError('required_text', f'{label}须填写文本')
    return value.strip()


def validate_draft(payload):
    title = _text(payload.get('title'), '目录名称')
    definitions = payload.get('specimens')
    members = payload.get('members')
    if not isinstance(definitions, list) or not isinstance(members, list) or not members:
        raise CatalogValidationError('invalid_members', '请提交标本定义和非空成员列表')

    specimens = {}
    for definition in definitions:
        if not isinstance(definition, dict):
            raise CatalogValidationError('invalid_specimen', '标本定义须为对象')
        specimen_id = definition.get('id')
        if not isinstance(specimen_id, str) or not _SPECIMEN_ID.fullmatch(specimen_id):
            raise CatalogValidationError('invalid_specimen_id', '标本身份格式无效')
        if specimen_id in specimens:
            raise CatalogValidationError('duplicate_specimen', '同一修订中的标本身份须唯一')
        name = _text(definition.get('name'), '标本名称')
        value = definition.get('value')
        if value is not None and not isinstance(value, str):
            raise CatalogValidationError('invalid_value', '显示值须为文本或空值')
        source = definition.get('source')
        if not isinstance(source, dict):
            raise CatalogValidationError('missing_source', '每件标本须提供馆藏出处')
        snapshot = SourceSnapshot(
            _text(source.get('id'), '来源标识'),
            _text(source.get('reference'), '出处定位'),
        )
        specimens[specimen_id] = SpecimenSnapshot(specimen_id, name, value, snapshot)

    ordered = []
    used = set()
    for member in members:
        if not isinstance(member, str) or member not in specimens:
            raise CatalogValidationError('unknown_member', '目录引用了未定义的标本')
        if member in used:
            raise CatalogValidationError('duplicate_member', '目录中出现重复成员')
        ordered.append(specimens[member])
        used.add(member)
    if len(used) != len(specimens):
        raise CatalogValidationError('unused_definition', '每件提交的标本都须列入目录')
    return title, tuple(ordered)


def validate_publishable_revision(revision: Revision):
    if revision.status != RevisionStatus.DRAFT:
        raise CatalogValidationError('already_published', '该修订已发布', 409)
    if len(revision.specimens) < 2:
        raise CatalogValidationError('incomplete_revision', '双屏目录至少需要两件标本', 409)
    for specimen in revision.specimens:
        _text(specimen.name, '标本名称')
        _text(specimen.source.id, '来源标识')
        _text(specimen.source.reference, '出处定位')
