from html import escape

from app.comparison.models import RequestIdentity
from app.results.models import ResultStatus
from app.web.workbench_view import document


_RESULT_LABELS = {
    ResultStatus.PENDING: '比对结果待查',
    ResultStatus.FAILED: '比对已终止',
    ResultStatus.NOT_FOUND: '未找到比对',
    ResultStatus.PUBLISHED: '双屏比对结果',
}


def render_public_result(result):
    status = ResultStatus(result['status'])
    title = _RESULT_LABELS[status]
    comparison_id = result['comparison_id']
    parts = [f'<h1>{title}</h1>', f'<p>比对 {comparison_id}</p>']
    if status == ResultStatus.PUBLISHED:
        parts.extend((f'<p>展陈修订 {result["revision_id"]}</p>', '<h2>实际完成顺序</h2><ol>'))
        measurement = result.get('measurement')
        if measurement is not None:
            parts.append(f'<p>有向格差：<strong data-delta="{measurement["delta"]}">'
                         f'{measurement["delta"]}</strong>（右屏减左屏）</p>')
        for screen in result['screens']:
            source = screen['source']
            screen_name = '左屏' if screen['screen_id'] == 'left' else '右屏'
            specimen = f'{screen["name"]}（{screen["specimen_id"]}）'
            value = screen['value']
            display = f'<p>{escape(value)}</p>' if value else ''
            reading = ''
            if screen.get('reading') is not None:
                reading = f'<p>格位 <strong>{screen["reading"]}</strong></p>'
            parts.append(
                f'<li><strong>{screen_name} {escape(specimen)}</strong>{display}'
                f'<p>出处 {escape(source["id"])} · {escape(source["reference"])}</p>'
                f'{reading}<p><time>{escape(screen["completed_at"])}</time></p></li>'
            )
        parts.append('</ol>')
    elif status == ResultStatus.FAILED:
        parts.append(f'<p>失败记录 {escape(result["failure"])}</p>')
    parts.append('<p><a href="/">查询其他比对</a></p>')
    return document(title, ''.join(parts))


class ResultRoutes:
    def __init__(self, query, receipts):
        self.query = query
        self.receipts = receipts

    def get_result(self, comparison_id, *, html=False):
        result = self.query.get_public_result(comparison_id)
        status = {
            ResultStatus.PENDING: 202, ResultStatus.FAILED: 409,
            ResultStatus.NOT_FOUND: 404, ResultStatus.PUBLISHED: 200,
        }[result['status']]
        return status, render_public_result(result) if html else result

    def post_reopen(self, comparison_id, payload, *, screen_id=None):
        identity = RequestIdentity.from_payload(payload, comparison_id, screen_id=screen_id)
        result = self.receipts.reopen(identity)
        status = {ResultStatus.RETRYABLE: 202, ResultStatus.PUBLISHED: 200, ResultStatus.FAILED: 409}[result['status']]
        return status, result
