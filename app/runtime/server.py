import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from app.alignment.models import AlignmentError
from app.alignment.repository import AlignmentRepository
from app.alignment.routes import AlignmentRoutes
from app.alignment.service import AlignmentService
from app.catalog.repository import CatalogRepository
from app.catalog.service import CatalogService
from app.catalog.staff_routes import CatalogRoutes
from app.catalog.validation import CatalogValidationError
from app.comparison.models import ComparisonError, positive_id
from app.comparison.repository import ComparisonRepository
from app.comparison.session_service import ComparisonSessionService
from app.results.public_routes import ResultRoutes
from app.results.query_service import ResultQueryService
from app.results.receipt_service import ReceiptService
from app.results.repository import ResultRepository
from app.runtime.clock import FixtureClock, SystemClock
from app.runtime.config import SAMPLE_DIRECTORY, read_config
from app.runtime.database import initialize_schema
from app.runtime.fixtures import DeliveryControl, load_workday_samples, run_workday_fixture
from app.settlement.repository import SettlementRepository
from app.settlement.service import SettlementService
from app.settlement.validator import SettlementValidationError
from app.web.comparison_routes import ComparisonRoutes
from app.web.workbench_view import document


@dataclass
class Application:
    catalog: CatalogRoutes
    comparison: ComparisonRoutes
    results: ResultRoutes
    delivery: DeliveryControl
    alignment: AlignmentRoutes | None = None


def build_application(database, *, clock=None, delivery=None, creation_open=True):
    initialize_schema(database)
    clock = clock if clock is not None else SystemClock()
    delivery = delivery if delivery is not None else DeliveryControl()
    catalog = CatalogService(database, CatalogRepository())
    sessions = ComparisonSessionService(database, ComparisonRepository(), catalog, creation_open=creation_open)
    settlement_repository = SettlementRepository()
    result_repository = ResultRepository()

    def save_formal(db, completion_id, completion):
        receipts.store_formal_result(db, completion_id, completion)

    settlement = SettlementService(database, sessions, catalog, settlement_repository, clock, save_formal)
    query = ResultQueryService(database, result_repository, settlement_repository, settlement)
    receipts = ReceiptService(database, result_repository, query, settlement, clock)
    alignment = AlignmentService(database, catalog, AlignmentRepository(), settlement_repository, clock)
    return Application(CatalogRoutes(catalog), ComparisonRoutes(catalog, sessions, settlement),
                       ResultRoutes(query, receipts), delivery, AlignmentRoutes(alignment, catalog))


class HttpInputError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


class DiscardResponse(Exception):
    pass


@dataclass(frozen=True)
class Response:
    status: int
    content: dict | str
    location: str | None = None


_REVISION = re.compile(r'/api/revisions/([0-9]+)(/publish)?')
_API_COMPARISON = re.compile(r'/api/comparisons/([0-9]+)/(requests|completions|reopen)')
_RESULT = re.compile(r'(/api)?/results/([0-9]+)')
_WORKBENCH = re.compile(r'/workbench/([0-9]+)')
_SCREEN = re.compile(r'/workbench/([0-9]+)/screens/(left|right)(?:/(select|finish|reopen))?')
_API_ALIGNMENT = re.compile(r'/api/alignment/revisions/([0-9]+)(/preview|/evidence|/sheets)?')
_ALIGNMENT = re.compile(r'/alignment/revisions/([0-9]+)(/preview|/evidence|/sheets)?')
_API_SHEET = re.compile(r'/api/alignment/sheets/([0-9]+)')
_SHEET = re.compile(r'/alignment/sheets/([0-9]+)')


def _positive_text(value, field):
    if not isinstance(value, str) or re.fullmatch(r'[0-9]{1,19}', value) is None:
        raise ComparisonError('invalid_number', f'{field}须为有效正整数')
    return positive_id(int(value), field)


def _unique_parameters(values):
    try:
        parsed = parse_qs(values, keep_blank_values=True, strict_parsing=True, max_num_fields=16,
                          encoding='utf-8', errors='strict')
    except (UnicodeError, ValueError) as error:
        raise HttpInputError('invalid_form', '请求参数格式无效') from error
    if any(len(values) != 1 for values in parsed.values()):
        raise HttpInputError('duplicate_field', '同一字段只能提交一次')
    return {name: values[0] for name, values in parsed.items()}


def _decoded_object(pairs):
    payload = {}
    for key, value in pairs:
        if key in payload:
            raise HttpInputError('duplicate_field', '同一 JSON 字段只能提交一次')
        payload[key] = value
    return payload


def _read_payload(handler, *, form):
    length = handler.headers.get('Content-Length', '0')
    if re.fullmatch(r'[0-9]{1,9}', length) is None:
        raise HttpInputError('invalid_length', '请求长度无效')
    size = int(length)
    if size > 256 * 1024:
        raise HttpInputError('payload_too_large', '请求数据超过 256 KiB', 413)
    if size == 0:
        return {}
    expected = 'application/x-www-form-urlencoded' if form else 'application/json'
    if handler.headers.get_content_type() != expected:
        raise HttpInputError('unsupported_media', '请求的内容类型不适用于此接口', 415)
    try:
        text = handler.rfile.read(size).decode('utf-8')
        if form:
            payload = _unique_parameters(text)
            for field in ('comparison_id', 'revision_id'):
                if field in payload:
                    payload[field] = _positive_text(payload[field], field)
            return payload
        payload = json.loads(text, object_pairs_hook=_decoded_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise HttpInputError('invalid_body', '请求体须为有效的 UTF-8 数据') from error
    if not isinstance(payload, dict):
        raise HttpInputError('not_an_object', 'JSON 请求须为对象')
    try:
        json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (UnicodeError, ValueError) as error:
        raise HttpInputError('invalid_body', '请求含无效文本或数值') from error
    return payload


def _record(app, comparison_id, payload, *, screen=None, form=False):
    alignment = app.comparison.alignment_mode(comparison_id)
    event = app.comparison.completion_event(comparison_id, payload, screen_id=screen,
                                            alignment=alignment, form=form)
    request_id = event.identity.request_id
    app.delivery.before_completion(request_id)
    outcome = app.comparison.record_completion(event)
    if not app.delivery.after_commit(request_id):
        raise DiscardResponse
    return outcome


def _dispatch_get(app, path, query):
    if path == '/':
        return Response(200, app.comparison.get_home())
    if path == '/results':
        comparison_id = _positive_text(_unique_parameters(query).get('comparison_id'), 'comparison_id')
        return Response(303, '', f'/results/{comparison_id}')
    if match := _RESULT.fullmatch(path):
        api, number = match.groups()
        return Response(*app.results.get_result(_positive_text(number, 'comparison_id'), html=api is None))
    if (match := _REVISION.fullmatch(path)) and match[2] is None:
        return Response(200, app.catalog.get_published(_positive_text(match[1], 'revision_id')))
    if match := _WORKBENCH.fullmatch(path):
        return Response(200, app.comparison.get_workbench(_positive_text(match[1], 'comparison_id')))
    if (match := _SCREEN.fullmatch(path)) and match[3] is None:
        return Response(200, app.comparison.get_screen(_positive_text(match[1], 'comparison_id'), match[2]))
    if (match := _ALIGNMENT.fullmatch(path)) and match[2] is None:
        return Response(200, app.alignment.render_staff(_positive_text(match[1], 'revision_id')))
    if (match := _ALIGNMENT.fullmatch(path)) and match[2] == '/preview':
        revision_id = _positive_text(match[1], 'revision_id')
        query_values = _unique_parameters(query)
        try:
            return Response(200, app.alignment.render_preview(revision_id, query_values))
        except AlignmentError as error:
            return Response(error.status,
                            app.alignment.render_rejection(revision_id, error))
    if (match := _SHEET.fullmatch(path)):
        return Response(200, app.alignment.render_sheet(_positive_text(match[1], 'sheet_id')))
    if match := _API_ALIGNMENT.fullmatch(path):
        revision_id = _positive_text(match[1], 'revision_id')
        action = match[2]
        if action is None:
            return Response(200, app.alignment.get_state(revision_id))
        if action == '/preview':
            query_values = _unique_parameters(query)
            try:
                return Response(200, app.alignment.preview(revision_id, query_values))
            except AlignmentError as error:
                content = {'error': {'code': error.code, 'message': str(error)}}
                if 'current' in error.extra:
                    content['current'] = error.extra['current']
                return Response(error.status, content)
        raise HttpInputError('route_not_found', '没有该页面或接口', 404)
    if match := _API_SHEET.fullmatch(path):
        return Response(200, app.alignment.get_sheet(_positive_text(match[1], 'sheet_id')))
    raise HttpInputError('route_not_found', '没有该页面或接口', 404)


def _dispatch_post_alignment(app, path, payload):
    match = _API_ALIGNMENT.fullmatch(path)
    if match is not None:
        revision_id = _positive_text(match[1], 'revision_id')
        if match[2] == '/evidence':
            return Response(200, app.alignment.post_evidence(revision_id, payload))
        if match[2] == '/sheets':
            return Response(201, app.alignment.post_sheet(revision_id, payload))
        raise HttpInputError('route_not_found', '没有该页面或接口', 404)
    match = _ALIGNMENT.fullmatch(path)
    if match is not None and match[2] in ('/evidence', '/sheets'):
        revision_id = _positive_text(match[1], 'revision_id')
        try:
            if match[2] == '/evidence':
                location = app.alignment.post_evidence_form(revision_id, payload)
            else:
                location = app.alignment.post_sheet_form(revision_id, payload)
            return Response(303, '', location)
        except AlignmentError as error:
            return Response(error.status, app.alignment.render_rejection(revision_id, error))
    return None


def _dispatch_post(app, path, payload):
    alignment = _dispatch_post_alignment(app, path, payload)
    if alignment is not None:
        return alignment
    if path == '/api/revisions/drafts':
        return Response(201, app.catalog.post_draft(payload))
    if (match := _REVISION.fullmatch(path)) and match[2] == '/publish':
        return Response(200, app.catalog.post_publish(_positive_text(match[1], 'revision_id'), payload))
    if path in ('/api/comparisons', '/workbench'):
        created = app.comparison.post_create(payload)
        if path == '/workbench':
            return Response(303, '', created['workbench_url'])
        return Response(201, created)
    if match := _API_COMPARISON.fullmatch(path):
        comparison_id = _positive_text(match[1], 'comparison_id')
        action = match[2]
        if action == 'requests':
            return Response(200, app.comparison.post_screen_request(comparison_id, payload))
        if action == 'completions':
            return Response(200, _record(app, comparison_id, payload))
        return Response(*app.results.post_reopen(comparison_id, payload))
    if (match := _SCREEN.fullmatch(path)) and match[3] is not None:
        number, screen, action = match.groups()
        comparison_id = _positive_text(number, 'comparison_id')
        if action == 'select':
            status = 200
            feedback = app.comparison.post_screen_request(comparison_id, payload, screen_id=screen)
        elif action == 'finish':
            status = 200
            feedback = _record(app, comparison_id, payload, screen=screen, form=True)
        else:
            status, feedback = app.results.post_reopen(comparison_id, payload, screen_id=screen)
        return Response(status, app.comparison.get_screen(comparison_id, screen, feedback=feedback))
    raise HttpInputError('route_not_found', '没有该页面或接口', 404)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def log_message(self, format, *args):
        pass

    def _handle(self):
        api = self.path.startswith('/api/')
        try:
            target = urlsplit(self.path)
            app = self.server.application
            if self.command == 'GET':
                response = _dispatch_get(app, target.path, target.query)
            else:
                payload = _read_payload(self, form=not api)
                response = _dispatch_post(app, target.path, payload)
        except DiscardResponse:
            self.close_connection = True
            return
        except (HttpInputError, CatalogValidationError, ComparisonError, SettlementValidationError,
                AlignmentError) as error:
            response = self._error(api, error.status, error.code, str(error),
                                   extra=getattr(error, 'extra', None))
        except (sqlite3.OperationalError, sqlite3.IntegrityError, TimeoutError):
            response = self._error(api, 503, 'retryable', '暂无法确认，请按原请求查询或重试')
        except ValueError:
            response = self._error(api, 400, 'invalid_request', '请求地址或字段无效')
        try:
            self._send(response)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _error(self, api, status, code, message, *, extra=None):
        if api:
            content = {'error': {'code': code, 'message': message}}
            if extra:
                content.update({key: value for key, value in extra.items() if key != 'violated'})
            return Response(status, content)
        content = document('请求未完成', f'<h1>请求未完成</h1><p>{escape(message)}</p>')
        return Response(status, content)

    def _send(self, response):
        if isinstance(response.content, str):
            content_type = 'text/html; charset=utf-8'
            body = response.content.encode('utf-8')
        else:
            content_type = 'application/json; charset=utf-8'
            body = json.dumps(response.content, ensure_ascii=False).encode('utf-8')
        self.send_response(response.status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if response.location is not None:
            self.send_header('Location', response.location)
        self.end_headers()
        self.wfile.write(body)


def _server(application, port):
    server = ThreadingHTTPServer(('127.0.0.1', port), _Handler)
    server.application = application
    return server


def serve(application, port=8765):
    with _server(application, port) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        server.serve_forever()


@contextmanager
def running_server(application):
    with _server(application, 0) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def main(argv=None):
    config = read_config(argv)
    if config.action == 'init':
        initialize_schema(config.database)
    elif config.action == 'serve':
        serve(build_application(config.database), config.port)
    else:
        samples = load_workday_samples(SAMPLE_DIRECTORY)
        with TemporaryDirectory(prefix='exhibit-demo-') as directory:
            app = build_application(Path(directory) / 'exhibit.sqlite3', clock=FixtureClock())
            with running_server(app) as base_url:
                run_workday_fixture(base_url, app.delivery, samples)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
