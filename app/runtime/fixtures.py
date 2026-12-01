import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.client import RemoteDisconnected
from pathlib import Path
from threading import Event, Lock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


@dataclass
class _DeliveryRule:
    hold_completion: bool
    hold_response: bool
    drop_response: bool
    before_seen: Event = field(default_factory=Event)
    after_seen: Event = field(default_factory=Event)
    allow_completion: Event = field(default_factory=Event)
    allow_response: Event = field(default_factory=Event)
    before_taken: bool = False
    after_taken: bool = False


class DeliveryControl:
    def __init__(self):
        self._lock = Lock()
        self._rules = {}

    def plan(self, request_id, *, hold_completion=False, hold_response=False, drop_response=False):
        with self._lock:
            if request_id in self._rules:
                raise ValueError('该请求已有投递安排')
            self._rules[request_id] = _DeliveryRule(hold_completion, hold_response, drop_response)

    def before_completion(self, request_id):
        with self._lock:
            rule = self._rules.get(request_id)
            if rule is None or rule.before_taken:
                return
            rule.before_taken = True
            rule.before_seen.set()
        if rule.hold_completion and not rule.allow_completion.wait(8):
            raise TimeoutError('登记前屏障未释放')

    def after_commit(self, request_id):
        with self._lock:
            rule = self._rules.get(request_id)
            if rule is None or rule.after_taken:
                return True
            rule.after_taken = True
            rule.after_seen.set()
        if rule.hold_response and not rule.allow_response.wait(8):
            raise TimeoutError('提交后屏障未释放')
        return not rule.drop_response

    def _rule(self, request_id):
        with self._lock:
            return self._rules[request_id]

    def wait_for(self, request_id, stage):
        rule = self._rule(request_id)
        signal = {'before_completion': rule.before_seen, 'after_commit': rule.after_seen}[stage]
        if not signal.wait(5):
            raise TimeoutError(f'未到达 {stage} 屏障')

    def release(self, request_id, stage):
        rule = self._rule(request_id)
        signal = {'before_completion': rule.allow_completion, 'after_commit': rule.allow_response}[stage]
        signal.set()


@dataclass(frozen=True)
class HttpResponse:
    status: int
    text: str
    headers: dict

    def json(self):
        return json.loads(self.text)


class HttpClient:
    def __init__(self, base_url):
        self.base_url = base_url

    def request(self, method, path, payload=None, *, form=False):
        data = None
        headers = {}
        if payload is not None:
            if form:
                data = urlencode(payload).encode('ascii')
                headers['Content-Type'] = 'application/x-www-form-urlencoded'
            else:
                data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                headers['Content-Type'] = 'application/json'
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        opener = build_opener(ProxyHandler({}))
        try:
            response = opener.open(request, timeout=12)
        except HTTPError as error:
            response = error
        with response:
            return HttpResponse(response.code, response.read().decode('utf-8'), dict(response.headers.items()))


def load_workday_samples(directory):
    directory = Path(directory)
    return tuple(
        json.loads((directory / filename).read_text(encoding='utf-8'))
        for filename in ('revision-1.json', 'revision-2.json')
    )


def require_equal(actual, expected, label):
    if actual != expected:
        raise AssertionError(f'{label}: expected {expected!r}, received {actual!r}')
    return actual


def _json(client, method, path, status, payload=None):
    response = client.request(method, path, payload)
    require_equal(response.status, status, path)
    return response.json()


def _release_catalog(client, sample):
    draft = _json(client, 'POST', '/api/revisions/drafts', 201, sample)
    path = f'/api/revisions/{draft["revision_id"]}/publish'
    return _json(client, 'POST', path, 200, {})['revision_id']


def _open_comparison(client, revision_id, requests):
    created = _json(client, 'POST', '/api/comparisons', 201, {'revision_id': revision_id})
    comparison_id = created['comparison_id']
    path = f'/api/comparisons/{comparison_id}'
    identities = {}
    for screen, (specimen, request_id) in requests.items():
        identity = {
            'comparison_id': comparison_id, 'revision_id': revision_id, 'screen_id': screen,
            'specimen_id': specimen, 'request_id': request_id,
        }
        accepted = _json(client, 'POST', f'{path}/requests', 200, identity)
        require_equal(accepted, {'status': 'accepted', 'identity': identity}, '原屏位受理')
        identities[screen] = identity
    return path, f'/api/results/{comparison_id}', identities


def _facts(result):
    return [
        [screen['screen_id'], screen['specimen_id'], screen['name'], screen['source']['reference'],
         screen['completion_sequence']]
        for screen in result['screens']
    ]


def _emit(case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    evidence = {
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': paths, 'oracle': oracle,
    }
    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True))


def run_workday_fixture(base_url, delivery, samples):
    client = HttpClient(base_url)
    first_revision = _release_catalog(client, samples[0])
    first_path, first_public, original = _open_comparison(client, first_revision, {
        'left': ('A', 'day-left'), 'right': ('B', 'day-right'),
    })
    left, right = original['left'], original['right']
    delivery.plan(left['request_id'], hold_completion=True)
    delivery.plan(right['request_id'], hold_response=True, drop_response=True)

    def finish(identity):
        return _json(client, 'POST', f'{first_path}/completions', 200, {**identity, 'result': 'completed'})

    with ThreadPoolExecutor(max_workers=2) as pool:
        left_reply = pool.submit(finish, left)
        try:
            delivery.wait_for(left['request_id'], 'before_completion')
            right_reply = pool.submit(finish, right)
            delivery.wait_for(right['request_id'], 'after_commit')
            pending = _json(client, 'GET', first_public, 202)
            require_equal(pending, {'status': 'pending', 'comparison_id': left['comparison_id']}, '公开待查')
            recovery = _json(client, 'POST', f'{first_path}/reopen', 202, right)
            expected_first = {'status': 'partial', 'identity': right, 'completion_sequence': 1}
            require_equal(recovery, {'status': 'retryable', 'identity': right, 'outcome': expected_first}, '原请求续办')
            delivery.release(left['request_id'], 'before_completion')
            left_outcome = left_reply.result(timeout=6)
            require_equal(left_outcome['status'], 'complete', '末屏先回包')
            require_equal(left_outcome['completion_sequence'], 2, '末屏完成序')
            require_equal(right_reply.done(), False, '右屏回包仍被扣留')
        finally:
            delivery.release(left['request_id'], 'before_completion')
            delivery.release(right['request_id'], 'after_commit')
        try:
            right_reply.result(timeout=6)
        except RemoteDisconnected:
            dropped = True
        else:
            dropped = False
        require_equal(dropped, True, '右屏提交后连接关闭')
    replay = finish(right)
    require_equal(replay, expected_first, '首屏重放的首次结局')

    first_result = _json(client, 'GET', first_public, 200)
    old_receipt = _json(client, 'POST', f'{first_path}/reopen', 200, right)
    first_expected = [['right', 'B', '文石', 'G041', 1], ['left', 'A', '方解石', 'G017', 2]]
    first_actual = require_equal(_facts(first_result), first_expected, '右、左实显事实')
    require_equal(first_result['revision_id'], first_revision, '正式结果绑定原修订')
    require_equal(first_result['comparison_id'], left['comparison_id'], '正式结果绑定原场次')
    require_equal(old_receipt['result'], first_result, '领取与公开事实一致')
    _emit(
        'V3.delivery_order', {'left': left, 'right': right, 'left_replied_while_right_held': True},
        first_expected, first_actual, first_expected, _facts(old_receipt['result']),
        ['app/runtime/fixtures.py', 'app/settlement/service.py', 'app/settlement/validator.py',
         'app/results/query_service.py', 'app/results/receipt_service.py'],
        '按登记屏障手算右屏序号为 1、左屏序号为 2，分别对照样例的 G041 和 G017 馆藏卡。',
    )

    second_revision = _release_catalog(client, samples[1])
    second_path, second_public, next_requests = _open_comparison(client, second_revision, {
        'left': ('A2', 'next-left'), 'right': ('B2', 'next-right'),
    })
    for screen in ('left', 'right'):
        identity = next_requests[screen]
        _json(client, 'POST', f'{second_path}/completions', 200, {**identity, 'result': 'completed'})
    second_result = _json(client, 'GET', second_public, 200)
    second_expected = [['left', 'A2', '柱状方解石', 'G117', 1], ['right', 'B2', '针状文石', 'G141', 2]]
    require_equal(_facts(second_result), second_expected, '巡展新场次事实')
    require_equal(second_result['revision_id'], second_revision, '巡展场次绑定新修订')
    history = _json(client, 'GET', first_public, 200)
    retrieved_again = _json(client, 'POST', f'{first_path}/reopen', 200, right)
    require_equal(history, first_result, '原公开结果原样保留')
    require_equal(retrieved_again, old_receipt, '同参复领的结果与回执不变')
    _emit(
        'V7.history_after_release', {'old_request': right, 'new_requests': next_requests},
        [first_expected, second_expected], [_facts(history), _facts(second_result)],
        {'revision_id': first_revision, 'facts': first_expected, 'same_receipt': True},
        {'revision_id': retrieved_again['result']['revision_id'], 'facts': _facts(retrieved_again['result']),
         'same_receipt': retrieved_again['receipt'] == old_receipt['receipt']},
        ['app/catalog/service.py', 'app/results/repository.py', 'app/results/query_service.py',
         'app/results/receipt_service.py'],
        '逐项对照两份样例的馆藏卡和各次确认顺序，复领回执与第一次实际领取的回执逐字段比较。',
    )
    return first_result, second_result
