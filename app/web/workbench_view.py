from html import escape

from app.comparison.models import ComparisonStatus


_SCREEN_NAMES = {'left': '左屏', 'right': '右屏'}
_STATUS = {
    'accepted': '选择已受理，请确认实显',
    'partial': '本屏已完成，等待全场结果',
    'complete': '两屏已完成',
    'retryable': '原请求可续办',
    'published': '原结果已领取',
    'failed': '场次已终止',
    'pending': '正式结果待查',
}
_STYLES = '''
body { margin: 0 auto; max-width: 64rem; padding: 1.25rem; background: #f8faf8;
       color: #183027; font: 1rem/1.55 system-ui, sans-serif; }
a { color: #145b44; } h1, h2 { line-height: 1.2; }
label, select, button { margin: .25rem 0; }
select, button { font: inherit; padding: .35rem .55rem; }
.screens { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr)); gap: 1rem; }
iframe { width: 100%; height: 25rem; border: 1px solid #b9ccc3; background: white; }
.screen { background: white; } .notice { border-left: .25rem solid #31745c; padding-left: .6rem; }
'''


def _esc(value):
    return escape(str(value), quote=True)


def document(title, body, *, body_class=''):
    return (
        '<!doctype html><html lang="zh"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{_esc(title)}</title><style>{_STYLES}</style></head>'
        f'<body class="{_esc(body_class)}"><main>{body}</main></body></html>'
    )


def render_home(revisions):
    if revisions:
        options = ''.join(
            f'<option value="{revision["id"]}">{_esc(revision["title"])}（修订 {revision["id"]}）</option>'
            for revision in revisions
        )
        create = (
            '<form method="post" action="/workbench"><label for="revision">发布修订</label> '
            f'<select name="revision_id" id="revision" required>{options}</select> '
            '<label for="mode">场次模式</label> '
            '<select name="mode" id="mode"><option value="normal">普通比对</option>'
            '<option value="alignment">对齐比对</option></select> '
            '<button>打开双屏工作台</button></form>'
        )
    else:
        create = '<p>尚无发布目录。请先提交并发布展陈修订。</p>'
    lookup = (
        '<h2>查询正式结果</h2><form method="get" action="/results">'
        '<label for="comparison">比对号</label> '
        '<input name="comparison_id" id="comparison" type="number" min="1" required> '
        '<button>查询</button></form>'
    )
    return document('科学馆双屏标本比对', '<h1>科学馆双屏标本比对</h1>' + create + lookup)


def render_workbench(workbench):
    comparison = workbench.comparison
    frames = ''.join(
        f'<iframe name="screen-{slot.screen_id}" title="{_SCREEN_NAMES[slot.screen_id]}" '
        f'src="/workbench/{comparison.id}/screens/{slot.screen_id}"></iframe>'
        for slot in workbench.screens
    )
    alignment = comparison.mode.value == 'alignment'
    body = (
        f'<h1>{_esc(workbench.revision.title)}</h1>'
        f'<p>比对 {comparison.id} · 修订 {comparison.revision_id}'
        f'{(" · 对齐场" if alignment else "")}</p>'
        f'<div class="screens">{frames}</div>'
        f'<p><a href="/results/{comparison.id}">查看公开结果</a> · <a href="/">选择展陈修订</a></p>'
    )
    return document('双屏工作台', body)


def _hidden(fields):
    return ''.join(
        f'<input type="hidden" name="{_esc(name)}" value="{_esc(value)}">'
        for name, value in fields.items()
    )


def _form(action, fields, button, extra=''):
    return (
        f'<form method="post" action="{_esc(action)}" target="_self">'
        f'{_hidden(fields)}{extra}<button>{_esc(button)}</button></form>'
    )


def render_screen_fragment(workbench, slot, request_id, outcome=None, feedback=None):
    comparison = workbench.comparison
    screen_id = slot.screen_id
    screen_name = _SCREEN_NAMES[screen_id]
    action = f'/workbench/{comparison.id}/screens/{screen_id}'
    fields = {
        'comparison_id': comparison.id, 'revision_id': comparison.revision_id,
        'screen_id': screen_id, 'request_id': request_id,
    }
    parts = [
        f'<section data-comparison="{comparison.id}" data-revision="{comparison.revision_id}" '
        f'data-screen="{screen_id}" data-request="{_esc(request_id)}">',
        f'<h2>{screen_name}</h2><p>比对 {comparison.id} · 修订 {comparison.revision_id}</p>',
    ]
    if feedback is not None:
        status = feedback['status']
        parts.append(f'<p class="notice" data-status="{_esc(status)}">{_esc(_STATUS[status])}</p>')
        if 'receipt' in feedback:
            parts.append(f'<p>回执 <strong>{_esc(feedback["receipt"]["receipt_id"])}</strong></p>')
        if feedback.get('failure'):
            parts.append(f'<p>失败记录 {_esc(feedback["failure"])}</p>')

    if slot.request is None and comparison.status in (ComparisonStatus.CREATED, ComparisonStatus.IN_PROGRESS):
        options = ''.join(
            f'<option value="{_esc(item.id)}">{_esc(item.name)}（{_esc(item.id)}）</option>'
            for item in workbench.revision.specimens
        )
        selector = (
            '<label for="specimen">标本</label> '
            '<select name="specimen_id" id="specimen" required>'
            f'<option value="">请选择</option>{options}</select> '
        )
        parts.append(_form(f'{action}/select', fields, '保存选择', selector))
    elif slot.request is not None:
        identity = slot.request.identity
        specimen = next(item for item in workbench.revision.specimens if item.id == identity.specimen_id)
        parts.append(f'<p>已选择 <strong>{_esc(specimen.name)}</strong>（{_esc(specimen.id)}）</p>')
        fields = identity.as_payload()
        alignment = comparison.mode.value == 'alignment'
        if outcome is not None:
            parts.append(f'<p>原提交结局：{_esc(_STATUS[outcome.status.value])}</p>')
            if outcome.reading is not None:
                parts.append(f'<p>已录格位：{outcome.reading}</p>')
        if comparison.status == ComparisonStatus.IN_PROGRESS and outcome is None:
            if alignment:
                reading = (
                    '<label for="reading">格位（有符号整数）</label> '
                    '<input name="reading" id="reading" type="text" inputmode="numeric" '
                    'pattern="[+-]?[0-9]+" required> '
                )
                parts.append(_form(f'{action}/finish', {**fields, 'result': 'completed'},
                                   '确认实际完成', reading))
            else:
                parts.append(_form(f'{action}/finish', {**fields, 'result': 'completed'}, '确认实际完成'))
        parts.append(_form(f'{action}/reopen', fields, '按原请求重开或领取'))
    else:
        parts.append('<p>场次已结束。</p>')
    parts.append(f'<p><a href="{action}">刷新本屏</a></p></section>')
    return document(screen_name, ''.join(parts), body_class='screen')
