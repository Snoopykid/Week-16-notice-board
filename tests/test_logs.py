from datetime import datetime, timedelta, timezone
import random
import re

from pymongo.collection import Collection
from pymongo.errors import PyMongoError
import pytest

from mongo_schema import initialize_database
from test_board import app


START = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
READS = ('find', 'find_one', 'aggregate', 'count_documents')


def run(run_id, *, minutes=0, status='ok', intent='search', failure_codes=()):
    return {'_id': run_id, 'mode': 'chat', 'intent': intent, 'started_at': START + timedelta(minutes=minutes),
            'status': status, 'duration_ms': 12, 'tool_count': 0, 'failure_codes': list(failure_codes)}


def get(app, query='', addr='127.0.0.1'):
    return app.test_client().get('/logs' + query, environ_base={'REMOTE_ADDR': addr})


def record_reads(monkeypatch, error=None):
    reads = []
    for name in READS:
        original = getattr(Collection, name)

        def wrapper(self, *args, _name=name, _original=original, **kwargs):
            reads.append((self.name, _name))
            if error is not None:
                raise error
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(Collection, name, wrapper)
    return reads


def test_board_has_logs_link(app):
    page = app.test_client().get('/').get_data(as_text=True)
    assert '/logs' in page and '실행 로그' in page


@pytest.mark.parametrize('addr', ['127.0.0.1', '::1'])
def test_loopback_can_open(app, addr):
    app.extensions['board_db'].agent_runs.insert_one(run('loopback-run', intent='intent_loopback'))
    response = get(app, addr=addr)
    assert response.status_code == 200
    assert response.mimetype == 'text/html'
    assert 'intent_loopback' in response.get_data(as_text=True)


@pytest.mark.parametrize('addr', ['10.0.0.5', '192.168.0.2', '2001:db8::1'])
@pytest.mark.parametrize('query', ['', '?run=remote-run', '?status=ok'])
def test_remote_access_is_404_without_db_read(app, monkeypatch, addr, query):
    app.extensions['board_db'].agent_runs.insert_one(run('remote-run', intent='intent_remote'))
    reads = record_reads(monkeypatch)
    response = get(app, query, addr)
    assert response.status_code == 404
    assert 'intent_remote' not in response.get_data(as_text=True)
    assert reads == []


@pytest.mark.parametrize('method', ['post', 'put', 'patch', 'delete'])
def test_write_methods_are_rejected(app, method):
    db = app.extensions['board_db']
    db.agent_runs.insert_one(run('kept-run'))
    db.agent_tool_calls.insert_one({'run_id': 'kept-run', 'tool': 'read_post', 'post_id': '501', 'order': 1,
                                    'retry': False, 'error': None, 'status': 'ok', 'duration_ms': 3})
    before = (list(db.agent_runs.find()), list(db.agent_tool_calls.find()))
    client = app.test_client()
    for path in ['/logs', '/logs?run=kept-run']:
        response = getattr(client, method)(path, json={'status': 'failed'},
                                           environ_base={'REMOTE_ADDR': '127.0.0.1'})
        assert response.status_code == 405
    assert (list(db.agent_runs.find()), list(db.agent_tool_calls.find())) == before


def test_list_is_newest_first_and_limited_to_100(app):
    db = app.extensions['board_db']
    db.agent_runs.insert_many([run(f'run-{index}', minutes=index, failure_codes=[f'c{index:03d}x'])
                               for index in random.sample(range(101), 101)])
    page = get(app).get_data(as_text=True)
    assert 'c000x' not in page
    positions = [page.find(f'c{index:03d}x') for index in range(100, 0, -1)]
    assert -1 not in positions
    assert positions == sorted(positions)


def test_empty_list(app):
    response = get(app)
    assert response.status_code == 200
    assert '저장된 실행이 없습니다' in response.get_data(as_text=True)


@pytest.fixture
def statuses(app):
    app.extensions['board_db'].agent_runs.insert_many([
        run(f'run-{status}', status=status, intent=f'intent_{status}')
        for status in ('ok', 'partial', 'timed_out')])


@pytest.mark.parametrize('status', ['ok', 'partial', 'timed_out'])
def test_status_filter(app, statuses, status):
    page = get(app, f'?status={status}').get_data(as_text=True)
    for other in ('ok', 'partial', 'timed_out'):
        assert (f'intent_{other}' in page) == (other == status)
    assert '알 수 없는 상태 필터' not in page


def test_status_filter_without_matches(app):
    app.extensions['board_db'].agent_runs.insert_one(run('run-ok', intent='intent_ok'))
    page = get(app, '?status=partial').get_data(as_text=True)
    assert 'intent_ok' not in page
    assert '저장된 실행이 없습니다' in page


@pytest.mark.parametrize('value', ['bogus', 'OK', 'failed'])
def test_unknown_status_shows_full_list(app, statuses, value):
    response = get(app, f'?status={value}')
    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert '알 수 없는 상태 필터' in page
    assert all(f'intent_{status}' in page for status in ('ok', 'partial', 'timed_out'))


def call(order, post_id, retry, error, duration_ms):
    return {'run_id': 'detail-run', 'tool': 'read_post', 'post_id': post_id, 'order': order, 'retry': retry,
            'error': error, 'status': 'failed' if error else 'ok', 'duration_ms': duration_ms}


def mcp_call(run_id, tool, post_id, seconds, duration_ms, error=None):
    return {'run_id': run_id, 'tool': tool, 'post_id': post_id, 'started_at': START + timedelta(seconds=seconds),
            'duration_ms': duration_ms, 'status': 'failed' if error else 'ok', 'error': error}


@pytest.fixture
def detail_run(app):
    db = app.extensions['board_db']
    db.agent_runs.insert_one(run('detail-run', status='partial', intent='intent_detail'))
    # 소요 시간을 행 표식으로 쓴다("1001 ms" 등). 역순으로 저장해 order 정렬을 확인한다.
    db.agent_tool_calls.insert_many(list(reversed([
        call(1, '501', False, 'tool_timeout', 1001),
        call(2, '501', True, 'tool_timeout', 1002),
        call(3, '501', True, None, 1003),
        call(4, '502', False, None, 1004),
        call(5, '502', False, None, 1005),
    ])))
    db.mcp_tool_calls.insert_many([
        mcp_call('detail-run', 'search_posts', None, 3, 2003),
        mcp_call('detail-run', 'read_post', '501', 2, 2002, 'tool_timeout'),
        mcp_call('detail-run', 'read_post', '501', 1, 2001, 'tool_timeout'),
        mcp_call('other-run', 'other_run_tool', None, 1, 2009),
    ])
    return get(app, '?run=detail-run')


def page_of(response):
    assert response.status_code == 200
    return response.get_data(as_text=True)


def row(page, marker):
    rows = [item for item in re.findall(r'<tr\b.*?</tr>', page, re.S) if marker in item]
    assert len(rows) == 1, marker
    return rows[0]


def cell_texts(row_html):
    return [re.sub(r'<[^>]+>', '', cell).strip() for cell in re.findall(r'<t[dh]\b.*?</t[dh]>', row_html, re.S)]


def test_run_detail_orders_and_formats_calls(detail_run):
    page = page_of(detail_run)
    positions = [page.find(f'{duration} ms') for duration in (1001, 1002, 1003, 1004, 1005, 2001, 2002, 2003)]
    assert -1 not in positions and positions == sorted(positions)
    failed, ok = cell_texts(row(page, '1001 ms')), cell_texts(row(page, '1004 ms'))
    assert {'read_post', '501', 'failed', 'tool_timeout'} <= set(failed)
    assert {'read_post', '502', 'ok', '-'} <= set(ok)
    assert 'other_run_tool' not in page and '2009 ms' not in page
    assert '기록된 도구 호출이 없습니다' not in page


def test_retry_label_counts_consecutive_retries(detail_run):
    page = page_of(detail_run)
    assert '재시도' not in row(page, '1001 ms')
    assert '재시도 1회차' in row(page, '1002 ms')
    assert '재시도 2회차' in row(page, '1003 ms')
    assert page.count('재시도 1회차') == 1 and page.count('재시도 2회차') == 1


def test_same_post_without_retry_flag_is_not_marked(detail_run):
    page = page_of(detail_run)
    assert '재시도' not in row(page, '1004 ms')
    assert '재시도' not in row(page, '1005 ms')
    for duration in (2001, 2002, 2003):
        assert '재시도' not in row(page, f'{duration} ms')


def test_list_formats_fields(app):
    db = app.extensions['board_db']
    db.agent_runs.insert_many([
        {**run('format-run', status='partial', intent='intent_format', failure_codes=['tool_timeout']),
         'duration_ms': 1234, 'tool_count': 3},
        {**run('clean-run', minutes=-1, intent='intent_clean'), 'duration_ms': 4321},
    ])
    page = get(app).get_data(as_text=True)
    formatted = cell_texts(row(page, 'intent_format'))
    local = START.astimezone().strftime('%Y-%m-%d %H:%M:%S')
    assert {local, 'chat', 'intent_format', 'partial', '1234 ms', '3', 'tool_timeout'} <= set(formatted)
    clean = cell_texts(row(page, 'intent_clean'))
    assert {'ok', '4321 ms', '-'} <= set(clean)


def test_run_detail_without_tool_calls(app):
    app.extensions['board_db'].agent_runs.insert_one(run('empty-run', intent='intent_empty'))
    response = get(app, '?run=empty-run')
    assert response.status_code == 200
    # 에이전트 쪽과 MCP 쪽에 각각 안내한다(3절 표의 문구 그대로).
    assert response.get_data(as_text=True).count('기록된 도구 호출이 없습니다') == 2


def test_run_detail_without_mcp_calls(app):
    db = app.extensions['board_db']
    db.agent_runs.insert_one(run('agent-only-run'))
    db.agent_tool_calls.insert_one(call(1, '501', False, None, 1001) | {'run_id': 'agent-only-run'})
    page = get(app, '?run=agent-only-run').get_data(as_text=True)
    assert '1001 ms' in page
    assert page.count('기록된 도구 호출이 없습니다') == 1


def test_unknown_run_keeps_list(app):
    app.extensions['board_db'].agent_runs.insert_one(run('known-run', intent='intent_known'))
    response = get(app, '?run=missing-run')
    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert '해당 실행을 찾을 수 없습니다' in page and 'intent_known' in page


def test_database_failure_uses_existing_error(app, monkeypatch):
    record_reads(monkeypatch, PyMongoError('down'))
    response = get(app)
    assert response.status_code == 500
    assert '저장소 요청에 실패했습니다' in response.get_data(as_text=True)


def test_log_indexes_are_idempotent(app):
    db = app.extensions['board_db']
    initialize_database(db)
    initialize_database(db)
    expected = {'agent_runs': ['started_at'], 'agent_tool_calls': ['run_id', 'order'],
                'mcp_tool_calls': ['run_id', 'started_at']}
    for name, fields in expected.items():
        keys = [[field for field, _ in index['key']] for index in db[name].index_information().values()]
        assert fields in keys, name
