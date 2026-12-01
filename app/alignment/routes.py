from html import escape

from app.alignment.models import AlignmentError, POLICY, POLICY_LABELS
from app.web.workbench_view import document


def _measurement_text(measurement, names):
    left = names.get(measurement.left_specimen_id, measurement.left_specimen_id)
    right = names.get(measurement.right_specimen_id, measurement.right_specimen_id)
    return (f'实测 {measurement.measurement_id}：{escape(left)}（{escape(measurement.left_specimen_id)}）'
            f' → {escape(right)}（{escape(measurement.right_specimen_id)}），格差 {measurement.delta}')


def _basis_text(basis):
    return '、'.join(f'实测 {item}' for item in basis) if basis else '（无）'


class AlignmentRoutes:
    def __init__(self, alignment, catalog):
        self.alignment = alignment
        self.catalog = catalog

    # -- JSON -----------------------------------------------------------
    def get_state(self, revision_id):
        return self.alignment.read_state(revision_id)

    def post_evidence(self, revision_id, payload, *, form=False):
        unexpected = set(payload) - {'activate', 'disable'}
        if unexpected:
            raise AlignmentError('unexpected_fields', '依据调整只接受 activate 与 disable', 422)
        return self.alignment.adjust(revision_id, _numbers(payload) if form else payload)

    def preview(self, revision_id, query):
        if set(query) != {'from_specimen_id', 'to_specimen_id'}:
            raise AlignmentError('invalid_query', '请提供 from_specimen_id 与 to_specimen_id', 422)
        return self.alignment.preview(revision_id, query['from_specimen_id'], query['to_specimen_id'])

    def post_sheet(self, revision_id, payload):
        unexpected = set(payload) - {'from_specimen_id', 'to_specimen_id', 'basis_token'}
        if unexpected:
            raise AlignmentError('unexpected_fields', '领单只接受两端与预览凭据', 422)
        return self.alignment.issue_sheet(revision_id, payload)

    def get_sheet(self, sheet_id):
        return self.alignment.read_sheet(sheet_id)

    def post_evidence_form(self, revision_id, payload):
        self.post_evidence(revision_id, payload, form=True)
        return f'/alignment/revisions/{revision_id}'

    def post_sheet_form(self, revision_id, payload):
        issued = self.post_sheet(revision_id, payload)
        return f'/alignment/sheets/{issued["sheet_id"]}'

    # -- HTML -----------------------------------------------------------
    def render_staff(self, revision_id):
        state = self.alignment.read_state(revision_id)
        revision = self.catalog.read_published_revision(revision_id)
        names = {item.id: item.name for item in revision.specimens}
        choices = self.alignment.available_measurements(revision_id)
        options = ''.join(
            f'<option value="{item.measurement_id}">{_measurement_text(item, names)}</option>'
            for item in choices
        )
        active = ', '.join(str(item) for item in state['active_measurement_ids']) or '（无）'
        sheet = (
            f'<p>本版练习单：<a href="/alignment/sheets/{state["sheet_id"]}">单 {state["sheet_id"]}</a></p>'
            if state['sheet_id'] is not None else '<p>本版尚未领单。</p>'
        )
        adjustment = (
            '<h2>启用或停用依据</h2>'
            '<form method="post" action="evidence">'
            f'<p><label>启用实测 <select name="activate"><option value="">不启用</option>{options}</select></label></p>'
            f'<p><label>停用实测 <select name="disable"><option value="">不停用</option>{options}</select></label></p>'
            '<button>提交依据调整</button></form>'
        )
        specimen_options = ''.join(
            f'<option value="{escape(item.id)}">{escape(item.name)}（{escape(item.id)}）</option>'
            for item in revision.specimens
        )
        preview = (
            '<h2>预览端点与格差</h2>'
            f'<form method="get" action="/alignment/revisions/{revision_id}/preview">'
            f'<label>起点 <select name="from_specimen_id">{specimen_options}</select></label> '
            f'<label>终点 <select name="to_specimen_id">{specimen_options}</select></label> '
            '<button>预览</button></form>'
        )
        body = (
            f'<h1>定位格依据维护 · 修订 {revision_id}</h1>'
            f'<p>{escape(revision.title)}</p>'
            f'<p class="notice" data-policy="{escape(POLICY)}">本展台承诺：{escape(POLICY_LABELS[POLICY])}</p>'
            f'<p>现用实测：{escape(active)}</p>'
            f'{sheet}{adjustment}{preview}'
            '<p><a href="/">返回首页</a></p>'
        )
        return document('定位格依据维护', body)

    def render_preview(self, revision_id, query):
        document_payload = self.preview(revision_id, query)
        revision = self.catalog.read_published_revision(revision_id)
        names = {item.id: item.name for item in revision.specimens}
        endpoint = (f'{escape(names.get(document_payload["from_specimen_id"], ""))}'
                    f'（{escape(document_payload["from_specimen_id"])}）→ '
                    f'{escape(names.get(document_payload["to_specimen_id"], ""))}'
                    f'（{escape(document_payload["to_specimen_id"])}）')
        body = (
            f'<h1>{endpoint} 的预览</h1>'
            f'<p>格差：<strong>{document_payload["delta"]}</strong></p>'
            f'<p>依据：{escape(_basis_text(document_payload["basis"]))}</p>'
            '<form method="post" action="/alignment/revisions/'
            f'{revision_id}/sheets">'
            f'<input type="hidden" name="from_specimen_id" value="{escape(document_payload["from_specimen_id"])}">'
            f'<input type="hidden" name="to_specimen_id" value="{escape(document_payload["to_specimen_id"])}">'
            f'<input type="hidden" name="basis_token" value="{escape(document_payload["basis_token"])}">'
            '<button>按此预览领单</button></form>'
            f'<p><a href="/alignment/revisions/{revision_id}">返回依据维护</a></p>'
        )
        return document('端点预览', body)

    def render_sheet(self, sheet_id):
        sheet = self.alignment.read_sheet(sheet_id)
        revision = self.catalog.read_published_revision(sheet['revision_id'])
        names = {item.id: item.name for item in revision.specimens}
        endpoints = (f'{escape(names.get(sheet["from_specimen_id"], ""))}'
                     f'（{escape(sheet["from_specimen_id"])}）→ '
                     f'{escape(names.get(sheet["to_specimen_id"], ""))}'
                     f'（{escape(sheet["to_specimen_id"])}）')
        body = (
            f'<h1>定位格练习单 {sheet["sheet_id"]}</h1>'
            f'<p>修订 {sheet["revision_id"]}</p>'
            f'<p>端点：{endpoints}</p>'
            f'<p>纸单格差：<strong data-delta="{sheet["delta"]}">{sheet["delta"]}</strong></p>'
            f'<p class="notice" data-policy="{escape(sheet["policy"])}">承诺：'
            f'{escape(POLICY_LABELS[sheet["policy"]])}</p>'
            f'<p>领单原据：{escape(_basis_text(sheet["original_basis"]))}</p>'
            f'<p>当前依据：{escape(_basis_text(sheet["current_basis"]))}</p>'
            f'<p><a href="/alignment/revisions/{sheet["revision_id"]}">查看本版依据</a> · '
            '<a href="/">返回首页</a></p>'
        )
        return document(f'练习单 {sheet_id}', body)

    def render_rejection(self, revision_id, error):
        detail = ''
        current = error.extra.get('current') if error.extra else None
        if current is not None:
            detail = (
                f'<p>当前格差：<strong>{current["delta"]}</strong></p>'
                f'<p>当前依据：{escape(_basis_text(current["basis"]))}</p>'
            )
        elif error.extra and 'current' in error.extra:
            detail = '<p>两端现已不相通。</p>'
        if error.extra and error.extra.get('original_basis'):
            detail += (f'<p>须保持在用的原据：'
                       f'{escape(_basis_text(error.extra["original_basis"]))}</p>')
        body = (
            '<h1>请求未完成</h1>'
            f'<p>{escape(str(error))}</p>{detail}'
            f'<p><a href="/alignment/revisions/{revision_id}">返回本版依据维护</a></p>'
        )
        return document('请求未完成', body)


def _numbers(payload):
    """HTML select values arrive as strings; JSON numbers stay numbers."""
    result = dict(payload)
    for name in ('activate', 'disable'):
        value = result.get(name)
        if isinstance(value, str):
            if value == '':
                result.pop(name)
                continue
            try:
                result[name] = int(value)
            except ValueError:
                raise AlignmentError('invalid_measurement', f'{name} 须为实测号', 422) from None
    return result
