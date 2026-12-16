# 기능 구현 명세서

## 1. 기능과 목적

- **intent:** [docs/intent/board-design.md](../intent/board-design.md) (무엇을, 왜, 어디까지는 이 문서에서 읽는다)

## 2. 입력과 결과

- **실행 조건:** 컴퓨터 브라우저에서 게시판(`/`), RAG 비교(`/rag/compare`), 실행 로그(`/logs`) 화면을 연다. 별도 조작이나 설정은 없다.
- **입력:** 없음. 기존 화면의 데이터와 사용자 조작은 지금과 같다.
- **결과:**
  - 세 화면이 같은 디자인(흰 배경, 읽기 좋은 글자, 절제된 강조색 하나, 같은 버튼·카드·입력창·간격 모양)으로 보인다.
  - 학습 노트 목록: 3열 카드 대신 한 줄에 글 하나씩 놓는 가로로 길고 얇은 카드 목록으로 보인다. 표시하는 글 정보는 지금과 같다.
  - RAG 비교 첫 화면: 페이지를 열면 질문 전부터 네 칸 제목(GPT + RAG, GPT 단독, Gemini + RAG, Gemini 단독)과 안내 문구 없는 빈 카드 4개가 보인다. 근거 목록 영역은 결과가 오기 전에는 보이지 않는다.
  - RAG 비교 요청 중: [비교]를 누르면 같은 카드 4개가 지워지지 않고 찾는 중 상태로 바뀐다. 응답이 오면 해당 카드 안에 답·모델명·근거 표시가 채워진다.
  - RAG 비교 되묻는 응답·실패: 안내는 상단 상태 줄에 보이고, 카드 4개는 첫 화면의 빈 카드 상태로 돌아간다.
  - 질문 전에는 카드가 없어야 한다는 기존 테스트(tests/test_board_design.py::test_compare_shows_four_busy_placeholders_before_response)는 위 동작에 맞게 바꾼다. 실패·재시도·근거 부족 표시 규칙은 rag-compare 명세를 따른다.
  - 위 두 가지 외의 화면 배치, 표시 데이터, 동작, 사용 순서는 바뀌지 않는다. 기존 자동 테스트가 모두 통과한다.
  - 저장하는 데이터는 없다.
  - 대상은 컴퓨터 화면 폭이다. 휴대폰 화면과 어두운 화면 모드는 대상이 아니다.
  - 열린 질문: 강조색은 설계 단계에서 시안으로 정한다. 주인님이 지정한 디자인 스킬 frontend-design(https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md)과 design-taste-frontend를 참고한다.

## 3. 동작 흐름

1. **요청:** 사용자가 컴퓨터 브라우저에서 `/`, `/rag/compare`, `/logs` 중 하나를 연다. 세 템플릿 모두 이미 같은 `static/board.css` 하나를 불러온다.
2. **처리:** 서버 처리, API, JS 동작은 바뀌지 않는다. 브라우저가 새 `board.css`를 적용한다. 이 파일 맨 위 `:root`에 색·글자·간격·모서리를 CSS 변수로 한 번만 정의하고, 모든 규칙이 그 변수만 쓴다.
3. **응답:** 세 화면이 같은 색, 글자, 버튼, 카드, 입력창, 표 모양으로 보인다. 문구와 요소 순서는 지금과 같다. 주인님 요청으로 두 가지만 바뀐다(2026-12-16).
   - 학습 노트 목록: 3열 카드 → 한 줄에 글 하나씩, 가로로 길고 얇은 카드 목록.
   - RAG 비교: 첫 화면부터 빈 카드 4개(GPT + RAG, GPT 단독, Gemini + RAG, Gemini 단독)가 보인다. [비교]를 누르면 같은 카드가 찾는 중 상태로 바뀌고, 응답이 오면 그 카드 안에 내용이 채워진다.

| 상황 | 기능 동작 | 사용자에게 보이는 결과 |
| --- | --- | --- |
| 정상 처리 | 새 CSS 적용 | 흰 배경, 진한 회색 본문, 강조색 하나로 칠한 기본 버튼·링크·포커스선 |
| 게시판 목록 | `.posts`를 1열로, `.post-card`를 가로 한 줄 카드(왼쪽 제목, 오른쪽 태그·작성자·날짜, 세로 padding 작게, 최소 높이 제거)로 바꿈 | 글이 위에서 아래로 한 줄씩 얇은 카드로 쌓임. 클릭하면 지금처럼 상세로 이동 |
| 게시판 상세·글쓰기 | `.tags`, `.comment`, `form`, `.actions` 모양만 바꿈 | 상세, 댓글, 글쓰기 폼이 같은 자리에 새 모양으로 보임 |
| AI 도우미 패널 | `#chat-panel`, `.chat-message`, `.chat-question`, `.chat-sources` 모양만 바꿈 | 오른쪽 아래 같은 위치에 새 카드 모양 패널로 보임 |
| RAG 비교: 첫 화면 | 페이지 로드 시 JS가 `#compare-cells`에 빈 카드 4개를 만든다. 각 카드는 `data-slot="<model>:<rag>"`, 제목(h3)만 있고 안내 문구·회색 막대·`aria-busy`는 없다. 근거 블록(`#compare-results`)은 숨김 | 질문 전부터 2×2 빈 카드와 네 칸 제목이 보임. 근거 목록은 안 보임 |
| RAG 비교: 비교 시작 | 입력 검사를 통과하면 같은 카드 4개를 지우지 않고 찾는 중 상태로 바꾼다(`aria-busy="true"`, 제목 아래 `.cell-placeholder` 회색 막대). 이전 결과가 있던 카드도 같은 방식으로 되돌린 뒤 바꾼다. 근거 블록을 보이고 "근거 찾는 중…"을 넣음 | 같은 자리 카드가 찾는 중 모양으로 바뀜 |
| RAG 비교: 입력 검사 실패(공백, 1000자 초과) | 요청 없음. 카드는 첫 화면 빈 카드 상태로, 근거 블록은 숨김 | 상단 상태 줄에 "질문을 1~1000자로 입력해 주세요." |
| RAG 비교: 응답 도착 | 각 셀의 `model`·`rag`로 `data-slot`이 맞는 카드를 찾아 `renderCell`로 채우고 `aria-busy`를 지운다. 응답에 없는 칸은 첫 화면 빈 카드로 되돌린다(지우지 않음) | 같은 자리 카드에 모델명·답·출처가 나타남. 다시 시도 버튼(`.secondary`)도 같은 카드 안 |
| RAG 비교: 되묻는 응답(`clarify`, cells 없음) | 카드 4개를 첫 화면 빈 카드로 되돌리고 근거 블록을 숨김 | 상단 상태 줄에 notice |
| RAG 비교: 요청 실패(503, 네트워크 끊김) | 카드 4개를 첫 화면 빈 카드로 되돌리고 근거 블록을 숨김 | 상단 상태 줄에 오류 문구 |
| 실행 로그 | `.log-table`, `.log-filter`, `select`를 공통 모양으로 맞춤 | 표 머리줄, 행 구분선, 선택 행(`aria-current`) 강조가 같은 색 체계로 보임 |
| 상태·오류 문구 | `#status`, `.chat-notice`, `[role=alert]`에 공통 경고색 하나 | 오류·안내 문구가 세 화면에서 같은 색 |
| 결과 없음(빈 목록, 로그 없음) | 기존 문구 그대로 둠, 글자색만 보조색 | "저장된 실행이 없습니다" 등이 같은 보조색으로 보임 |
| 처리 실패(CSS를 못 불러옴) | 별도 처리 없음, 지금과 같음 | 브라우저 기본 모양으로 보이지만 기능은 동작 |
| 휴대폰 폭·다크 모드 | 대상 아님. 기존 `@media` 규칙은 지우지 않고 그대로 둠(새 색 변수만 씀) | 지금보다 나빠지지 않는 정도 |

### 3-1. 변경 범위

- **영향받는 사용자와 화면:** 게시판 사용자 전원. 게시판(목록·상세·글쓰기·댓글·AI 도우미 패널), RAG 비교, 실행 로그 세 화면.
- **수정·추가 파일:**
  - `static/board.css`: 다시 쓴다(공통 모양 + 학습 노트 1열 목록 + 빈 카드 모양 `.cell-placeholder`).
  - `static/rag_compare.js`: 카드 하나를 상태별로 바꾸는 작은 함수 하나(`setSlot(panel, 'empty'|'busy')`: 제목만 / 제목+회색 막대+`aria-busy`)를 두고, 로드 시 빈 카드 4개 생성, submit 시작·되묻는 응답·실패·응답에 없는 칸에서 이 함수로 같은 카드를 바꾼다. 카드를 `cells.replaceChildren()`이나 `remove()`로 지우는 코드는 없앤다. `renderCell`과 다시 시도 로직, API 호출은 그대로 둔다.
  - `templates/rag_compare.html`: 빈 카드가 첫 화면에 보이도록 `#compare-cells`를 숨김 영역인 `<section id="compare-results" hidden>` 밖(바로 뒤)으로 옮긴다. `#compare-results`에는 근거 제목과 `#compare-evidence`만 남는다. id는 바꾸지 않는다.
  - 그 밖의 템플릿과 `static/board.js`는 수정하지 않는다. 기존 클래스명·id·`hidden`·`.visually-hidden` 규칙은 이름과 효과를 그대로 유지한다(JS와 테스트가 기대는 값).
- **API·데이터 변경:** 없음. DB, 라우트, 응답 형식, 외부 글꼴·라이브러리 추가 없음.
- **디자인 기준(frontend-design 참고):**
  - 색 변수: `--bg` #ffffff, `--surface` #fafaf9, `--text` #1f2328, `--muted` #6b7280, `--line` #e5e7eb, `--accent` #2f6b4f, `--accent-soft` #eef5f0, `--danger` #b42318.
  - 글자: 설치 없이 쓰는 시스템 글꼴 `"Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif`. 본문 16px, 줄간격 1.7. 제목 크기 단계 4개(32/24/18/14px)만 사용.
  - 간격: 4의 배수(4·8·12·16·24·32·48)만 사용.
  - 모서리: 버튼·입력 6px, 카드 10px 두 가지만.
  - 버튼: 기본=강조색 채움, `.secondary`=흰 바탕+테두리, `.danger`=경고색 글자+테두리. 높이 통일.
  - 카드: 흰 바탕+얇은 테두리, 그림자 없음(AI 도우미 패널만 떠 있는 패널이라 약한 그림자 유지). 카드 hover의 위로 뜨는 움직임은 테두리색 변화로 바꾼다.
  - 표: 머리줄 보조색 작은 글자, 행 구분선만, 선택 행은 `--accent-soft` 배경.
- **강조색(결정):** 짙은 녹색 #2f6b4f. 주인님이 시안 3개(남색·짙은 녹색·먹색) 중 골랐다. 지금 화면 색과 이어진다.
- **선택한 방식과 이유:**
  - CSS 한 파일 재작성을 골랐다. 세 템플릿이 이미 같은 CSS를 쓰므로 템플릿을 건드리지 않아도 된다. 학습 노트 1열 목록도 CSS만으로 된다.
  - RAG 빈 카드(2026-12-16 갱신, 주인님 결정): 첫 화면부터 카드 4개를 두고, 요청 중·되묻는 응답·실패 때 지우지 않고 상태만 바꾼다. 카드를 템플릿(Jinja)에 직접 쓰는 대안은 버렸다. 빈 상태로 되돌리는 JS가 어차피 필요해서, 제목을 템플릿과 JS 두 곳에 두게 되기 때문이다. `#compare-results`를 늘 보이고 근거만 따로 숨기는 대안도 있었지만, 기존 테스트들이 `#compare-results` 숨김을 "근거 영역 숨김"으로 보고 있어서 카드만 밖으로 빼는 쪽이 바뀌는 곳이 적다. 빈 카드 이름 4개는 서버 순서(`rag.py`의 `CHAT_PROVIDERS` × RAG 있음/없음)와 같게 둔다. 칸마다 따로 채우는 방식은 버렸다. 서버가 4칸을 한 응답으로 주므로 스트리밍이나 칸별 API를 새로 만들어야 하기 때문이다.
  - 버린 대안: 템플릿에 새 클래스 추가(로그 상태 배지 등)는 템플릿을 바꿔 테스트 위험이 생겨 뺐다. CSS 프레임워크(Tailwind 등)나 웹 글꼴은 의존성 추가라 뺐다. 화면별 CSS 파일 분리는 통일 목표와 반대라 뺐다.
  - design-taste-frontend는 홍보용 사이트 기준(히어로, 사진, 연출)이라 이번에는 색·글자 절제 원칙만 참고하고, 기본 기준은 frontend-design으로 잡았다.
- **위험 항목:**
  - 빈 카드 순서가 서버 `cells` 순서와 어긋나면 엉뚱한 칸에 답이 들어간다. 자리를 채울 때 셀의 `model`·`rag` 값(`data-slot`)으로 칸을 찾게 한다.
  - 4절 테스트 중 `test_compare_shows_four_busy_placeholders_before_response`(질문 전 카드 0개), `test_compare_clarify_removes_placeholders`·`test_compare_failure_removes_placeholders`(빈 카드 0개 기대)는 새 동작과 어긋난다. 검증 봇이 "빈 카드 4개 유지, `aria-busy`·`.cell-placeholder` 없음"으로 바꿔야 한다.
  - JS 로드 전 아주 짧은 순간에는 카드가 없다가 생긴다(`defer` 스크립트). 화면이 작아 눈에 띄지 않을 것으로 보지만, 거슬리면 템플릿 직접 작성 대안으로 바꿀 수 있다.
  - RAG 비교·실행 로그 화면에는 게시판의 메뉴 버튼과 footer가 없다. 배치 변경 금지라 이번에는 추가하지 않는다. 그래서 "같은 앱처럼" 느낌이 덜할 수 있다. 추가하려면 범위를 바꿔야 한다.
  - 실행 로그의 상태(ok/failed)는 클래스가 없어 색 배지로 만들 수 없다. 글자로만 보인다.
  - 브라우저 테스트(`tests/test_board_browser.py`)는 모양 값을 검사하지 않는다. 그래서 디자인 일치는 자동 테스트로 잡히지 않고 5절 유저 테스트에 달려 있다.
  - Pretendard가 설치되지 않은 PC는 맑은 고딕으로 보인다(의도한 대체).

## 4. 완료 기준과 검증

자동화 테스트의 파일이나 함수와 기대 동작을 기록한다. 실제 호출과 모의 응답을 구분한다.

| 테스트 상황 | 확인 방법 | 테스트 위치 (파일::함수) | 실제/모의 | 기대 결과 | 검증 이유 |
| --- | --- | --- | --- | --- | --- |
| 설계 승인 커밋(`333a921`) 이후 작업 트리 | `templates/rag_compare.html` 밖의 템플릿과 `static/board.js`는 `git diff --stat` 출력 확인. `rag_compare.html`은 `333a921`판에서 `#compare-cells` 줄을 `</section>` 바로 뒤로 옮긴 결과와 줄 단위(앞뒤 공백·빈 줄 제외)로 비교 | tests/test_board_design.py::test_templates_and_board_js_unchanged_except_compare_cells_move | 실제(git·파일) | 다른 템플릿·board.js 변경 0. `rag_compare.html`은 `#compare-cells`(id·class 그대로)가 `<section id="compare-results" hidden>` 바로 뒤로 옮겨진 것 말고 같음. `#compare-results` 안에는 근거 제목과 `#compare-evidence`만 | 3-1절이 허용한 이동 말고 템플릿·board.js를 건드려 기존 id·클래스·동작이 바뀌는 일 |
| 새 `board.css` | `:root` 블록의 변수 값과 글꼴 문자열, 외부 리소스 여부를 파일에서 읽음 | tests/test_board_design.py::test_css_defines_design_tokens_once | 실제(파일) | `:root` 하나에 색 변수 8개가 3-1절 값 그대로(`--accent` #2f6b4f), Pretendard·Malgun Gothic 포함, `@import`·`@font-face`·`url(` 없음 | 강조색·색 체계가 설계와 다름, 웹 글꼴 등 의존성 추가 |
| 새 `board.css` | `:root` 밖의 속성 값에 16진수 색이 있는지 검사 | tests/test_board_design.py::test_css_colors_only_through_variables | 실제(파일) | `:root` 밖 16진수 색 0개(모든 규칙이 변수만 사용, `@media` 포함) | 변수 밖에 남은 옛 색으로 화면마다 색이 달라짐 |
| 새 `board.css` | 모든 `border-radius` 값을 변수까지 풀어 검사 | tests/test_board_design.py::test_css_radius_two_values_only | 실제(파일) | 값이 6px·10px·0 뿐 | 모서리 모양이 요소마다 제각각 |
| 새 `board.css`(`@media` 블록 제외) | `padding`·`margin`·`gap` 계열 px 값을 변수까지 풀어 검사 | tests/test_board_design.py::test_css_spacing_multiples_of_four | 실제(파일) | 모든 px 값이 4의 배수 | 간격 규칙 위반으로 들쭉날쭉한 배치 |
| 새 `board.css` | `.post-card`·`.comment` 규칙의 `box-shadow`, `.post-card:hover`의 `transform`, `.cell-placeholder` 규칙 존재 검사 | tests/test_board_design.py::test_cards_have_no_shadow_or_lift | 실제(파일) | 카드 그림자 없음(또는 none), hover에 translate 없음, `.cell-placeholder` 규칙 있음 | 카드 그림자·위로 뜨는 움직임이 남음, 빈 카드 모양 누락 |
| 1280×900 화면, 게시판 `/`, `/api/posts`가 글 6개 반환 | Chrome(Playwright)에서 `#posts > .post-card` 위치·크기 측정 | tests/test_board_design.py::test_post_list_is_one_column_thin_rows | 모의(`/api/posts` 응답), 화면은 실제 브라우저 | 6개 카드의 x 좌표가 같고 위에서 아래로 한 줄에 하나, 너비 = 목록 너비, 높이 96px 미만, 제목(h3)이 태그·작성자 정보보다 왼쪽 | 3열 배치가 남음, 카드가 두껍게 남음, 제목·정보 위치가 설계와 다름 |
| 1280×900 화면에서 `/`, `/rag/compare`, `/logs` 각각 | 계산된 스타일(`getComputedStyle`)로 배경·본문색·글꼴·크기·줄간격 확인 | tests/test_board_design.py::test_three_pages_share_base_style (3개 파라미터) | 모의(`/api/posts`만), 나머지는 테스트 DB의 실제 Flask 응답 | 세 화면 모두 흰 배경, 본문색 rgb(31, 35, 40), 글꼴 첫 항목 Pretendard, 16px, 줄간격 27.2px(1.7) | 세 화면 중 하나라도 다른 기본 모양으로 보임 |
| 게시판 머리 메뉴와 RAG 비교 [비교] 버튼 | 기본 버튼·`.secondary` 버튼의 배경색과 높이 측정 | tests/test_board_design.py::test_buttons_use_accent_and_same_height | 모의(`/api/posts`), 화면은 실제 브라우저 | 기본 버튼 배경 rgb(47, 107, 79)(#2f6b4f), `.secondary` 흰 배경, 두 버튼 높이 같음, [비교] 버튼도 강조색 | 강조색이 버튼에 안 쓰임, 버튼 높이 불일치 |
| RAG 비교: 페이지를 연 직후, 공백만 입력 후, 올바른 질문 입력 후 [비교]. 서버 응답을 테스트가 직접 보낼 때까지 보류 | 첫 화면 `#compare-cells` 확인 후 카드에 표시(`data-test-mark`)를 남김 → 공백 [비교] → 올바른 질문 [비교] 후 응답 전 확인 → 응답 보낸 뒤 같은 카드 확인, 요청 본문 기록 | tests/test_board_design.py::test_compare_shows_four_busy_placeholders_before_response | 모의(`page.route`로 `/api/rag/compare` 지연 응답) | 첫 화면에 빈 카드 4개(GPT + RAG, GPT 단독, Gemini + RAG, Gemini 단독 순, `data-slot` `gpt:true`·`gpt:false`·`gemini:true`·`gemini:false`, 자식은 제목 h3 하나뿐, `aria-busy`·`.cell-placeholder` 없음)가 보이고 결과 영역(`#compare-results`)은 숨김. 공백이면 상태 줄 안내, 빈 카드 4개 그대로, 결과 숨김. 올바른 질문이면 응답 전에 같은 카드 요소(표시 유지) 4개가 `aria-busy="true"`와 `.cell-placeholder`를 갖고 "근거 찾는 중" 표시. 응답 뒤 같은 카드(표시·`data-slot` 유지)에 답이 채워지고 `aria-busy`·`.cell-placeholder` 없음. 요청 본문은 `{question}` 그대로 | 첫 화면에 카드가 없음, 응답 뒤에야 카드가 생김, 빈 카드를 새 카드로 갈아치움, 입력 검사 실패에 카드가 지워지거나 찾는 중으로 바뀜, API 호출 형식 변경 |
| RAG 비교: 응답 `cells`에 GPT + RAG, Gemini 단독 두 칸만 있음 | 찾는 중 카드에 표시를 남김 → 응답 후 네 카드 확인 | tests/test_board_design.py::test_compare_partial_cells_reset_missing_slots_to_empty | 모의(`page.route` 지연 응답) | 카드 4개 그대로(같은 요소), 1·4번째 카드에 답, 2·3번째 카드는 첫 화면 빈 카드(제목 h3만, `data-slot` 유지), `aria-busy`·`.cell-placeholder` 0개, 결과 영역 보임, [비교] 다시 누를 수 있음 | 응답에 없는 칸이 찾는 중으로 남거나 지워짐 |
| RAG 비교: 입력 검사 실패(빈 문자열, 공백, 1001자) × (첫 화면, 결과가 채워진 뒤) | 카드에 표시를 남김 → [비교] → 카드·상태 줄·결과 영역·요청 횟수 확인 | tests/test_board_design.py::test_compare_invalid_input_keeps_empty_cards (6개 파라미터) | 모의(`page.route`) | 상태 줄에 "질문을 1~1000자로 입력해 주세요.", 같은 카드 4개가 첫 화면 빈 카드(이전 답 없음), 결과 영역 숨김, [비교] 다시 누를 수 있음, 이번 [비교]로는 요청 없음 | 입력 검사 실패에 카드가 지워짐, 이전 결과가 남음, 잘못된 질문을 서버로 보냄 |
| RAG 비교: 결과가 채워진 뒤 같은 질문으로 다시 [비교], 응답 보류 후 새 답 응답 | 채운 카드에 표시를 남김 → 다시 [비교] 후 응답 전 확인 → 새 응답 후 확인 | tests/test_board_design.py::test_compare_again_turns_filled_cards_busy | 모의(`page.route` 지연 응답) | 응답 전 같은 카드 4개가 찾는 중(`aria-busy="true"`, `.cell-placeholder`)이고 이전 답·모델명이 없음, "근거 찾는 중" 표시. 새 응답 뒤 같은 카드에 새 답 | 다시 비교할 때 카드를 지우고 새로 만들거나 이전 답이 찾는 중 카드에 남음 |
| RAG 비교: 서버가 `cells`를 섞인 순서(Gemini 단독, GPT+RAG, Gemini+RAG, GPT 단독)로 반환 | 카드 순서별 제목·답·모델명 확인 | tests/test_board_design.py::test_compare_fills_cells_by_model_and_rag_not_order | 모의(`page.route`) | 카드 순서는 늘 GPT + RAG, GPT 단독, Gemini + RAG, Gemini 단독이고 각 카드에 `model`·`rag`가 맞는 답과 모델명이 들어감 | 응답 순서대로 채워 엉뚱한 칸에 답이 들어감(3-1절 위험 항목) |
| RAG 비교: 카드가 찾는 중으로 바뀐 뒤 `clarify` 응답(cells 없음, notice 있음) | 찾는 중 카드 4개(`data-slot` 순서) 확인 후 표시를 남김 → 응답 후 카드·결과 영역·상태 줄 확인 | tests/test_board_design.py::test_compare_clarify_removes_placeholders | 모의(`page.route` 지연 응답) | 같은 카드 4개가 첫 화면 빈 카드로 되돌아감(제목 h3만, `aria-busy`·`.cell-placeholder` 없음), 결과 영역 숨김, 상단 상태 줄에 notice, [비교] 다시 누를 수 있음 | 질문 확인 안내 뒤에도 카드가 찾는 중으로 남거나 카드가 사라짐 |
| RAG 비교: 카드가 찾는 중으로 바뀐 뒤 503 오류 응답 / 네트워크 끊김 | 찾는 중 카드 4개(`data-slot` 순서) 확인 후 표시를 남김 → 실패 후 카드·결과 영역·상태 줄 확인 | tests/test_board_design.py::test_compare_failure_removes_placeholders (`server_503`, `network`) | 모의(`page.route` 지연 후 503 응답·`abort`) | 같은 카드 4개가 첫 화면 빈 카드로 되돌아감(제목 h3만, `aria-busy`·`.cell-placeholder` 없음), 결과 영역 숨김, 상단 상태 줄에 오류 문구(503은 서버 메시지 그대로), [비교] 다시 누를 수 있음 | 요청 실패 뒤 카드가 영원히 "불러오는 중"으로 남거나 카드가 사라짐 |
| 지금 되는 기능 전체(게시판·AI 도우미·RAG 비교·다시 시도·실행 로그) | `BOARD_TEST_MONGODB_URI`로 `.venv/Scripts/python.exe -m pytest -q` | 전체 pytest(tests/ 전부) | 테스트별 실제 DB / 모의 모델 | 실패 0. 건너뜀은 기존과 같은 6개(브라우저 URL 2개, 모델 실호출 4개)만 | 디자인 변경이 기존 기능·문구·id를 깨뜨림 |
| 세 화면이 눈으로 보기에 같은 앱처럼 보임, 강조색 절제, 상세·글쓰기·댓글·AI 도우미 패널·실행 로그 표 모양, 링크·포커스선 색, 경고·보조 글자색 | 자동 테스트 없음 → 5절 1~9행 | - | - | 5절 참고 | 계산 스타일 몇 개로는 전체 인상과 요소별 모양을 판단할 수 없음 |

최종 검증 결과(1회차, `877229c`, 격리 MongoDB 127.0.0.1:27018): 머지 가능. 승인 테스트 `tests/test_board_design.py`와 4·5절이 승인본(검증 봇 세션 기록 복원본, Orca 체크포인트 `43cb965`)과 줄 끝을 빼고 동일, how-to-song 대비 tests/ 변경은 이 파일 추가뿐. `tests/test_board_design.py` 3회 반복 각 16 통과·0 건너뜀, 전체 `python -m pytest -q -rs` 293 통과·0 실패·6 건너뜀(실제 호출 4, `BOARD_BROWSER_URL` 필요 브라우저 2), `node --check static/board.js`·`git diff --check` 종료 코드 0.

최종 검증 결과(2회차, `3cc1e26`, 격리 MongoDB 127.0.0.1:27018): 머지 가능. 승인 테스트 2개와 명세 2개가 승인본(r2) SHA256과 일치. how-to-song 대비 tests/ 내용 변경은 `test_board_design.py` 추가와 `test_rag_compare.py`의 빈 카드 검사 1곳(0개→4개, `aria-busy`·`.cell-placeholder` 0개 확인 추가, 3절과 일치)뿐이고 나머지는 줄 끝 문자 변경. 삭제·약화·skip 추가 없음, summary-list 문서 없음. `test_board_design.py`+`test_rag_compare.py` 3회 반복 각 143 통과·0 건너뜀, 전체 301 통과·0 실패·6 건너뜀. 브라우저 테스트 2개는 `BOARD_BROWSER_URL`로 PR 서버(시드 데이터 넣은 임시 DB)에 2회 실행해 모두 통과, 구현 보고의 실패와 MCP stdio 503은 재현되지 않음. 참고: 이 커밋에서 `tests/test_rag_compare.py`·`docs/intent/board-design.md`가 CRLF로 저장되어 `git diff --check`가 종료 코드 2(`cr-at-eol` 허용 시 0).

### 4-1. 최종 검증 기록

검증 봇이 최종 검증마다 한 줄씩 추가한다. 실패 횟수는 이 표로 센다.

| 회차 | 날짜 | PR·커밋 | 판정 (머지 가능/수정 필요) | 이유 |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-16 | [`877229c`](https://github.com/Snoopykid/Week-16-notice-board/pull/2) (PR #2) | 머지 가능 | 승인 테스트·4·5절이 승인본과 동일(삭제·약화·skip 추가·기준 커밋 변경 없음), 4절 테스트 16개 3회 모두 통과, 전체 293 통과·6 건너뜀 |
| 2 | 2026-12-16 | [`3cc1e26`](https://github.com/Snoopykid/Week-16-notice-board/pull/2) (PR #2) | 머지 가능 | 승인본 해시 일치, 테스트 삭제·약화·skip 추가 없음, 두 테스트 파일 143개 3회 모두 통과, 전체 301 통과·6 건너뜀, 브라우저 테스트 2개 별도 실행 통과, PR에서만 생긴 실패 없음. 이후 b82baf9는 줄 끝(LF)만 정리, 내용 동일(git diff --ignore-cr-at-eol 비어 있음) |

## 5. 유저 테스트 검증

사용자가 브라우저에서 따라 할 절차를 기록한다. 직접 확인한 결과에만 확인 완료를 표시한다.

| 테스트 상황 | 확인 방법 | 기대 결과 | 검증 이유 | 확인 완료 |
| --- | --- | --- | --- | --- |
| 1. 컴퓨터 브라우저(가로 1280px 이상), 서버 실행 | `/` 게시판 목록 열기 | 흰 배경, 진한 회색 글자, 강조색(짙은 녹색 #2f6b4f)은 [+ 학습 기록 남기기]·링크·포커스선 정도에만 보임. 문서처럼 차분함 | 강조색 남용, 옛 베이지 배경·색이 남음 | [ ] |
| 2. 글이 여러 개 있는 게시판 목록 | 학습 노트 목록을 위아래로 훑어보고 카드 하나 클릭 | 한 줄에 글 하나씩 가로로 길고 얇은 카드. 왼쪽 제목, 오른쪽 태그·작성자·날짜. 마우스를 올리면 카드가 뜨지 않고 테두리 색만 바뀜. 클릭하면 지금처럼 상세로 이동 | 1열이지만 두꺼운 카드, 제목 훑어보기 불편, 클릭 동작 깨짐 | [ ] |
| 3. 게시판 상세·글쓰기·댓글 | 글 하나 열어 태그·본문·[AI 요약]·[수정]·[삭제] 버튼과 댓글 폼 보기, [+ 학습 기록 남기기]로 글쓰기 화면 보기(저장하지 않음) | 요소 자리와 순서는 지금과 같고 버튼 높이·모서리·입력창 모양이 통일됨. [삭제]는 빨간 글자+테두리, [수정]은 흰 바탕+테두리 | 화면 배치가 바뀜, 버튼 모양 불일치 | [ ] |
| 4. 게시판 오른쪽 아래 [AI 도우미] | 패널 열고 질문 하나 보내기 | 같은 위치에 새 카드 모양 패널, 약한 그림자는 이 패널에만. 대화·출처 표시가 지금처럼 동작 | 패널 위치·동작 변화, 다른 카드에 그림자 | [ ] |
| 5. `/rag/compare` | 페이지를 열어 질문 전 화면 보기 → 질문 입력 후 [비교] 누르고 응답이 올 때까지 지켜보기 → 같은 질문으로 [비교] 한 번 더 | 열자마자 2×2 빈 카드 4개(GPT + RAG, GPT 단독, Gemini + RAG, Gemini 단독)가 제목만 있고 안내 문구·회색 막대 없이 보이며 근거 목록은 안 보임. 누르면 같은 카드가 제목+회색 막대(찾는 중)로 바뀌고 근거 영역에 "근거 찾는 중…". 응답이 오면 같은 자리 카드에 모델명·답·출처가 채워짐. 다시 누르면 채워진 카드가 다시 찾는 중으로 바뀐 뒤 새 답으로 채워짐 | 첫 화면이 비어 있음, 카드가 늦게 뜸, 채울 때 카드가 깜빡이며 자리가 바뀜, 엉뚱한 칸에 답 | [ ] |
| 6. `/rag/compare`, 실패 칸이 있을 때(모델 미설정 등 가능할 때만) | 실패 칸의 [다시 시도] 누르기 | 다시 시도 버튼은 흰 바탕+테두리이고 같은 카드 안에서 결과가 바뀜 | 채운 카드에서 다시 시도가 깨짐 | [ ] |
| 7. `/logs` (실행 기록이 있을 때) | 표와 상태 필터 보기, 행 하나 선택 | 머리줄은 작은 보조색 글자, 행 구분선만, 선택한 행은 옅은 녹색(#eef5f0) 배경. 기록이 없으면 "저장된 실행이 없습니다"가 보조색 | 표 모양이 다른 화면과 따로 놂 | [ ] |
| 8. 세 화면 오가기 | `/` → [RAG 비교] → 뒤로 → [실행 로그] 순서로 이동 | 세 화면이 같은 색·글자·버튼·카드 모양이라 같은 앱처럼 보임(RAG 비교·실행 로그에 메뉴·footer가 없는 것은 설계상 그대로) | 화면마다 다른 앱처럼 보임 | [ ] |
| 9. 오류·안내 문구 | RAG 비교에서 빈 질문으로 [비교], `/logs?status=zzz`로 알 수 없는 상태 필터 열기 | 안내·오류 문구가 세 화면에서 같은 경고색(#b42318 계열). RAG 비교에서는 안내가 위쪽 상태 줄에 나오고 카드 4개는 제목만 있는 빈 카드로 남음(앞서 결과가 있었으면 빈 카드로 돌아감) | 화면마다 다른 오류 색, 안내 뒤 카드가 사라지거나 이전 답이 남음 | [ ] |
