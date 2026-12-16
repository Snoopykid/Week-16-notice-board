"""게시판 디자인 개선(docs/spec/board-design.md) 4절 회귀 테스트."""
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from test_board import app  # noqa: F401  (pytest fixture)

BASE_COMMIT = '333a921'  # 설계 승인 시점. 템플릿·board.js는 3-1절이 허용한 이동 말고는 바뀌면 안 된다.
COMPARE_TEMPLATE = 'templates/rag_compare.html'
CELLS_LINE = '<div id="compare-cells" class="feature-grid"></div>'
CSS = Path('static/board.css').read_text(encoding='utf-8')
TOKENS = {'--bg': '#ffffff', '--surface': '#fafaf9', '--text': '#1f2328', '--muted': '#6b7280',
          '--line': '#e5e7eb', '--accent': '#2f6b4f', '--accent-soft': '#eef5f0', '--danger': '#b42318'}
ACCENT_RGB = 'rgb(47, 107, 79)'
TEXT_RGB = 'rgb(31, 35, 40)'
WHITE = 'rgb(255, 255, 255)'
HEADINGS = ['GPT + RAG', 'GPT 단독', 'Gemini + RAG', 'Gemini 단독']
QUESTION = '큐로 BFS 구현할 때 방문 표시는 언제 해?'


def root_vars():
    block = re.search(r':root\s*\{([^}]*)\}', CSS)
    assert block, ':root 블록이 없다'
    return {name: value.strip().lower() for name, value in re.findall(r'(--[\w-]+)\s*:\s*([^;]+)', block.group(1))}


def resolve(value, variables):
    return re.sub(r'var\((--[\w-]+)\)', lambda match: variables.get(match.group(1), match.group(0)), value)


def without_media(css):
    """@media 블록을 뺀 CSS. 설계상 기존 @media 규칙은 색만 바꾸고 그대로 둔다."""
    out, index = [], 0
    for match in re.finditer(r'@media[^{]*\{', css):
        if match.start() < index:
            continue
        out.append(css[index:match.start()])
        depth, cursor = 1, match.end()
        while depth:
            depth += {'{': 1, '}': -1}.get(css[cursor], 0)
            cursor += 1
        index = cursor
    return ''.join(out) + css[index:]


def rules(css):
    return re.findall(r'([^{}]+)\{([^{}]*)\}', css)


def git(*args):
    result = subprocess.run(['git', *args], capture_output=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_templates_and_board_js_unchanged_except_compare_cells_move():
    # 3-1절: rag_compare.html에서 #compare-cells를 <section id="compare-results" hidden> 바로 뒤로 옮기는 것만 허용
    assert git('diff', '--stat', BASE_COMMIT, '--', 'templates', f':!{COMPARE_TEMPLATE}', 'static/board.js') == ''
    expected = [line.strip() for line in git('show', f'{BASE_COMMIT}:{COMPARE_TEMPLATE}').splitlines() if line.strip()]
    expected.remove(CELLS_LINE)
    section_end = expected.index('</section>')
    assert expected[section_end - 3:section_end] == [
        '<section id="compare-results" hidden>', '<h2>검색된 게시판 근거</h2>', '<div id="compare-evidence"></div>']
    expected.insert(section_end + 1, CELLS_LINE)
    actual = [line.strip() for line in Path(COMPARE_TEMPLATE).read_text(encoding='utf-8').splitlines() if line.strip()]
    assert actual == expected  # 들여쓰기·빈 줄 말고는 이동 외 변경 없음


def test_css_defines_design_tokens_once():
    variables = root_vars()
    for name, value in TOKENS.items():
        assert variables.get(name) == value, name
    assert len(re.findall(r':root\s*\{', CSS)) == 1
    assert 'pretendard' in CSS.lower() and 'malgun gothic' in CSS.lower()
    assert '@import' not in CSS and '@font-face' not in CSS and 'url(' not in CSS  # 외부 글꼴·리소스 없음


def test_css_colors_only_through_variables():
    body = re.sub(r':root\s*\{[^}]*\}', '', CSS, count=1)
    hexes = re.findall(r'[:\s,(](#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?(?:[0-9a-fA-F]{2})?)(?![\w-])', body)
    assert hexes == []


def test_css_radius_two_values_only():
    variables = root_vars()
    values = re.findall(r'border-radius\s*:\s*([^;}]+)', CSS)
    assert values
    for value in values:
        for token in resolve(value.replace('!important', ''), variables).split():
            assert token in {'6px', '10px', '0'}, value


def test_css_spacing_multiples_of_four():
    variables = root_vars()
    for selector, declarations in rules(without_media(CSS)):
        for prop, value in re.findall(r'((?:padding|margin|gap|row-gap|column-gap)[\w-]*)\s*:\s*([^;]+)', declarations):
            for number in re.findall(r'(-?\d+(?:\.\d+)?)px', resolve(value, variables)):
                assert float(number) % 4 == 0, f'{selector.strip()} {prop}: {value}'


def test_cards_have_no_shadow_or_lift():
    for selector, declarations in rules(CSS):
        if '.post-card' in selector or '.comment' in selector:
            shadow = re.search(r'box-shadow\s*:\s*([^;]+)', declarations)
            assert not shadow or shadow.group(1).strip() == 'none', selector
        if '.post-card:hover' in selector:
            assert 'translate' not in declarations, selector
    assert '.cell-placeholder' in CSS


@contextmanager
def desktop_page(app, handle=None):  # noqa: F811
    from playwright.sync_api import Error, sync_playwright

    client = app.test_client()

    def bridge(route):
        if handle and handle(route, urlsplit(route.request.url).path):
            return
        response = client.get(urlsplit(route.request.url).path)
        route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel='chrome')
        except Error as error:
            if 'distribution' in str(error) and 'not found' in str(error):
                pytest.skip('Chrome is required for the isolated browser regression')
            raise
        with browser:
            page = browser.new_page(viewport={'width': 1280, 'height': 900})
            page.route('http://board.test/**', bridge)
            yield page


POSTS = [{'id': str(number), 'title': f'노트 {number}', 'author': '테스터', 'tags': ['3주차', 'BFS'],
          'created_at': '2026-12-01T00:00:00Z', 'updated_at': '2026-12-01T00:00:00Z', 'comment_count': 0}
         for number in range(1, 7)]


def serve_posts(route, path):
    if path == '/api/posts':
        route.fulfill(json={'posts': POSTS})
        return True
    return False


def test_post_list_is_one_column_thin_rows(app):  # noqa: F811
    from playwright.sync_api import expect

    with desktop_page(app, serve_posts) as page:
        page.goto('http://board.test/')
        cards = page.locator('#posts > .post-card')
        expect(cards).to_have_count(len(POSTS))
        container = page.locator('#posts').bounding_box()
        boxes = [cards.nth(i).bounding_box() for i in range(len(POSTS))]
        for previous, box in zip(boxes, boxes[1:]):
            assert abs(box['x'] - previous['x']) < 1
            assert box['y'] >= previous['y'] + previous['height'] - 1  # 한 줄에 하나
        for index, box in enumerate(boxes):
            assert box['width'] >= container['width'] - 2
            assert box['height'] < 96, f'카드 {index} 높이 {box["height"]}'  # 기존 최소 184px의 절반 이하
            card = cards.nth(index)
            title = card.locator('h3').bounding_box()
            assert title['x'] < card.locator('.tags').bounding_box()['x']  # 왼쪽 제목, 오른쪽 태그·메타
            assert title['x'] < card.locator('.meta').bounding_box()['x']


def computed(page, selector, *props):
    return page.locator(selector).first.evaluate(
        '(el, props) => props.map(p => getComputedStyle(el)[p])', list(props))


@pytest.mark.parametrize('path', ['/', '/rag/compare', '/logs'])
def test_three_pages_share_base_style(app, path):  # noqa: F811
    with desktop_page(app, serve_posts) as page:
        page.goto(f'http://board.test{path}')
        backgrounds = [computed(page, selector, 'backgroundColor')[0] for selector in ('html', 'body')]
        assert WHITE in backgrounds and set(backgrounds) <= {WHITE, 'rgba(0, 0, 0, 0)'}
        color, family, size, line_height = computed(page, 'body', 'color', 'fontFamily', 'fontSize', 'lineHeight')
        assert color == TEXT_RGB
        assert family.startswith('"Pretendard"') or family.startswith('Pretendard')
        assert size == '16px' and line_height == '27.2px'


def test_buttons_use_accent_and_same_height(app):  # noqa: F811
    with desktop_page(app, serve_posts) as page:
        page.goto('http://board.test/')
        primary = page.locator('header .button:not(.secondary)')
        secondary = page.locator('header .button.secondary').first
        assert computed(page, 'header .button:not(.secondary)', 'backgroundColor')[0] == ACCENT_RGB
        assert computed(page, 'header .button.secondary', 'backgroundColor')[0] == WHITE
        assert abs(primary.bounding_box()['height'] - secondary.bounding_box()['height']) < 1
        page.goto('http://board.test/rag/compare')
        assert computed(page, '#compare-form button', 'backgroundColor')[0] == ACCENT_RGB


def cell(model, use_rag):
    return {'model': model, 'model_name': f'test-{model}', 'rag': use_rag, 'status': 'ok',
            'answer': f'{model}-{"rag" if use_rag else "solo"}-answer', 'sources': [], 'error': None,
            'insufficient_evidence': False}


ORDERED = [cell('gpt', True), cell('gpt', False), cell('gemini', True), cell('gemini', False)]
SLOTS = ['gpt:true', 'gpt:false', 'gemini:true', 'gemini:false']  # data-slot 값 = <model>:<rag>
COMPARE = {'intent': 'semantic_search', 'notice': None,
           'evidence': [{'post_id': '7', 'revision': 1, 'chunk_no': 0, 'scope': 'full', 'title': 'BFS'}]}


def held_compare(pending, requests):
    def handle(route, path):
        if path == '/api/rag/compare':
            requests.append(route.request.post_data_json)
            pending.append(route)  # 테스트가 직접 응답할 때까지 보류 = 지연 응답
            return True
        return False
    return handle


def wait_pending(page, pending):
    for _ in range(100):
        if pending:
            return pending.pop(0)
        page.wait_for_timeout(50)
    raise AssertionError('비교 요청이 서버로 가지 않았다')


def expect_empty_cards(page):
    """첫 화면 빈 카드 4개: 순서·data-slot·제목만, aria-busy·.cell-placeholder·안내 문구 없음."""
    from playwright.sync_api import expect

    panels = page.locator('#compare-cells article')
    expect(panels).to_have_count(4)
    expect(page.locator('#compare-cells [aria-busy]')).to_have_count(0)
    expect(page.locator('#compare-cells .cell-placeholder')).to_have_count(0)
    for index, (heading, slot) in enumerate(zip(HEADINGS, SLOTS)):
        panel = panels.nth(index)
        expect(panel).to_have_attribute('data-slot', slot)
        expect(panel).to_be_visible()
        expect(panel.get_by_role('heading')).to_have_text(heading)
        expect(panel).not_to_have_class(re.compile(r'(^|\s)cell-placeholder(\s|$)'))
        assert panel.evaluate('el => [...el.children].map(child => child.tagName)') == ['H3']  # 제목만
        expect(panel).to_have_text(heading)
    return panels


def expect_busy_cards(page):
    from playwright.sync_api import expect

    panels = page.locator('#compare-cells article')
    expect(panels).to_have_count(4)
    expect(page.locator('#compare-cells article[aria-busy="true"]')).to_have_count(4)
    for index, (heading, slot) in enumerate(zip(HEADINGS, SLOTS)):
        expect(panels.nth(index)).to_have_attribute('data-slot', slot)
        expect(panels.nth(index).get_by_role('heading')).to_have_text(heading)
        expect(panels.nth(index).locator('.cell-placeholder')).to_have_count(1)
    return panels


def mark_cards(page):
    """카드 요소에 표시를 남겨, 같은 요소가 유지되는지(지우고 새로 만들지 않는지) 확인한다."""
    page.locator('#compare-cells article').evaluate_all(
        'els => els.forEach((el, i) => { el.dataset.testMark = String(i); })')


def expect_same_cards(page):
    from playwright.sync_api import expect

    panels = page.locator('#compare-cells article')
    expect(panels).to_have_count(4)
    for index in range(4):
        expect(panels.nth(index)).to_have_attribute('data-test-mark', str(index))


def start_compare(page, question=QUESTION):
    page.goto('http://board.test/rag/compare')
    page.get_by_label('질문').fill(question)
    page.get_by_role('button', name='비교').click()


def test_compare_shows_four_busy_placeholders_before_response(app):  # noqa: F811
    from playwright.sync_api import expect

    pending, requests = [], []
    with desktop_page(app, held_compare(pending, requests)) as page:
        page.goto('http://board.test/rag/compare')
        expect_empty_cards(page)  # 질문 전부터 빈 카드 4개, 근거 블록은 숨김
        expect(page.locator('#compare-results')).to_be_hidden()
        mark_cards(page)

        page.get_by_label('질문').fill('   ')  # 입력 검사 실패면 빈 카드 그대로, 요청 없음
        page.get_by_role('button', name='비교').click()
        expect(page.locator('#status')).to_have_text('질문을 1~1000자로 입력해 주세요.')
        expect_empty_cards(page)
        expect(page.locator('#compare-results')).to_be_hidden()

        page.get_by_label('질문').fill(QUESTION)
        page.get_by_role('button', name='비교').click()
        expect_busy_cards(page)  # 같은 카드가 찾는 중 상태로 바뀜
        expect_same_cards(page)
        expect(page.locator('#compare-results')).to_be_visible()
        expect(page.locator('#compare-evidence')).to_contain_text('근거 찾는 중')

        wait_pending(page, pending).fulfill(json={**COMPARE, 'cells': ORDERED})
        panels = page.locator('#compare-cells article')
        expect(page.locator('#compare-cells [aria-busy]')).to_have_count(0)
        expect(page.locator('#compare-cells article .cell-placeholder')).to_have_count(0)
        expect_same_cards(page)  # 같은 카드를 그 자리에서 채움
        for index, (slot, item) in enumerate(zip(SLOTS, ORDERED)):
            expect(panels.nth(index)).to_have_attribute('data-slot', slot)
            expect(panels.nth(index)).to_contain_text(item['answer'])
        assert requests == [{'question': QUESTION}]  # API 호출 형식 그대로


def test_compare_partial_cells_reset_missing_slots_to_empty(app):  # noqa: F811
    from playwright.sync_api import expect

    pending = []
    with desktop_page(app, held_compare(pending, [])) as page:
        start_compare(page)
        expect_busy_cards(page)
        mark_cards(page)
        wait_pending(page, pending).fulfill(json={**COMPARE, 'cells': [ORDERED[3], ORDERED[0]]})
        panels = page.locator('#compare-cells article')
        expect(panels.nth(0)).to_contain_text(ORDERED[0]['answer'])
        expect(panels.nth(3)).to_contain_text(ORDERED[3]['answer'])
        expect_same_cards(page)  # 응답에 없는 칸도 지우지 않음
        expect(page.locator('#compare-cells [aria-busy]')).to_have_count(0)
        expect(page.locator('#compare-cells .cell-placeholder')).to_have_count(0)
        for index in (1, 2):  # 응답에 없는 칸은 첫 화면 빈 카드로
            panel = panels.nth(index)
            expect(panel).to_have_attribute('data-slot', SLOTS[index])
            expect(panel).to_have_text(HEADINGS[index])
            assert panel.evaluate('el => [...el.children].map(child => child.tagName)') == ['H3']
        expect(page.locator('#compare-results')).to_be_visible()
        expect(page.get_by_role('button', name='비교')).to_be_enabled()


@pytest.mark.parametrize('question', ['', '   ', 'a' * 1001], ids=['empty', 'spaces', 'over_1000'])
@pytest.mark.parametrize('after_result', [False, True], ids=['first_screen', 'after_result'])
def test_compare_invalid_input_keeps_empty_cards(app, question, after_result):  # noqa: F811
    from playwright.sync_api import expect

    pending, requests = [], []
    with desktop_page(app, held_compare(pending, requests)) as page:
        page.goto('http://board.test/rag/compare')
        expect_empty_cards(page)
        if after_result:
            page.get_by_label('질문').fill(QUESTION)
            page.get_by_role('button', name='비교').click()
            wait_pending(page, pending).fulfill(json={**COMPARE, 'cells': ORDERED})
            expect(page.locator('#compare-cells article').nth(0)).to_contain_text(ORDERED[0]['answer'])
            expect(page.locator('#compare-results')).to_be_visible()
        mark_cards(page)
        page.get_by_label('질문').fill(question)
        page.get_by_role('button', name='비교').click()
        expect(page.locator('#status')).to_have_text('질문을 1~1000자로 입력해 주세요.')
        expect_empty_cards(page)  # 이전 결과가 있었어도 첫 화면 빈 카드로
        expect_same_cards(page)
        expect(page.locator('#compare-results')).to_be_hidden()
        expect(page.get_by_role('button', name='비교')).to_be_enabled()
        page.wait_for_timeout(200)
        assert len(requests) == int(after_result)  # 입력 검사 실패는 요청하지 않음


def test_compare_again_turns_filled_cards_busy(app):  # noqa: F811
    from playwright.sync_api import expect

    pending = []
    with desktop_page(app, held_compare(pending, [])) as page:
        start_compare(page)
        wait_pending(page, pending).fulfill(json={**COMPARE, 'cells': ORDERED})
        panels = page.locator('#compare-cells article')
        expect(panels.nth(0)).to_contain_text(ORDERED[0]['answer'])
        mark_cards(page)

        page.get_by_role('button', name='비교').click()
        expect_busy_cards(page)  # 채운 카드가 지워지지 않고 다시 찾는 중으로
        expect_same_cards(page)
        for index, item in enumerate(ORDERED):
            expect(panels.nth(index)).not_to_contain_text(item['answer'])
            expect(panels.nth(index)).not_to_contain_text(item['model_name'])
        expect(page.locator('#compare-evidence')).to_contain_text('근거 찾는 중')

        refreshed = [{**item, 'answer': f'{item["answer"]}-2'} for item in ORDERED]
        wait_pending(page, pending).fulfill(json={**COMPARE, 'cells': refreshed})
        expect(page.locator('#compare-cells [aria-busy]')).to_have_count(0)
        expect_same_cards(page)
        for index, item in enumerate(refreshed):
            expect(panels.nth(index)).to_contain_text(item['answer'])


def test_compare_fills_cells_by_model_and_rag_not_order(app):  # noqa: F811
    from playwright.sync_api import expect

    shuffled = [ORDERED[3], ORDERED[0], ORDERED[2], ORDERED[1]]

    def handle(route, path):
        if path == '/api/rag/compare':
            route.fulfill(json={**COMPARE, 'cells': shuffled})
            return True
        return False

    with desktop_page(app, handle) as page:
        start_compare(page)
        panels = page.locator('#compare-cells article')
        expect(panels).to_have_count(4)
        expect(page.locator('#compare-cells [aria-busy="true"]')).to_have_count(0)
        for index, (heading, item) in enumerate(zip(HEADINGS, ORDERED)):
            expect(panels.nth(index).get_by_role('heading')).to_have_text(heading)
            expect(panels.nth(index)).to_contain_text(item['answer'])
            expect(panels.nth(index)).to_contain_text(item['model_name'])


def test_compare_clarify_removes_placeholders(app):  # noqa: F811
    from playwright.sync_api import expect

    pending = []
    with desktop_page(app, held_compare(pending, [])) as page:
        start_compare(page)
        expect_busy_cards(page)
        mark_cards(page)
        wait_pending(page, pending).fulfill(
            json={'intent': 'clarify', 'notice': 'NOTICE-FIXTURE', 'evidence': [], 'cells': []})
        expect(page.locator('#status')).to_have_text('NOTICE-FIXTURE')
        expect_empty_cards(page)  # 빈 카드 4개로 되돌아감
        expect_same_cards(page)
        expect(page.locator('#compare-results')).to_be_hidden()
        expect(page.get_by_role('button', name='비교')).to_be_enabled()


@pytest.mark.parametrize('failure', ['server_503', 'network'])
def test_compare_failure_removes_placeholders(app, failure):  # noqa: F811
    from playwright.sync_api import expect

    pending = []
    with desktop_page(app, held_compare(pending, [])) as page:
        start_compare(page)
        expect_busy_cards(page)
        mark_cards(page)
        route = wait_pending(page, pending)
        if failure == 'server_503':
            route.fulfill(status=503, json={'error': {'code': 'model_unavailable', 'message': 'FAIL-FIXTURE'}})
            expect(page.locator('#status')).to_have_text('FAIL-FIXTURE')
        else:
            route.abort('failed')
            expect(page.locator('#status')).not_to_have_text(re.compile(r'^$|비교 중'))
        expect_empty_cards(page)  # 빈 카드 4개로 되돌아감
        expect_same_cards(page)
        expect(page.locator('#compare-results')).to_be_hidden()
        expect(page.get_by_role('button', name='비교')).to_be_enabled()
