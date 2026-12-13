# 기능 구현 명세서

## 1. 기능과 목적

- **기능명:** RAG 비교 (`/rag/compare`, 게시판 상단의 "RAG 비교" 버튼)
- **사용 상황:** 게시판 사용자가 같은 질문에 대해 모델(GPT·Gemini)과 RAG 사용 여부에 따라 답이 어떻게 달라지는지 보고 싶을 때, 비교 화면에서 질문을 한 번 보낸다.
- **목적:** 게시판 근거를 넣은 답(RAG)과 넣지 않은 답을 두 모델에 대해 한 화면에서 나란히 비교해, RAG가 답의 정확성·근거성에 주는 효과와 모델 간 차이를 바로 확인한다.

## 2. 입력과 결과

- **실행 조건:** 비교 화면에서 질문을 입력하고 "비교" 버튼을 누른다. 질문은 비어 있으면 안 된다. 서버에 GPT·Gemini 키와 모델명이 설정되어 있어야 하며, 없는 모델의 칸은 실패로 표시한다. 현재 OpenAI만 연동되어 있으므로 Gemini 연동도 이 기능 범위에 포함한다.
- **입력:**
  - 질문 텍스트 (사용자 입력)
  - 칸 재시도 시: 재시도할 칸(모델 + RAG 사용 여부)과 처음 검색한 근거
- **결과:**
  - 2×2 결과 4칸: GPT+RAG, GPT 단독, Gemini+RAG, Gemini 단독. 각 칸에 실제 모델명(예: 설정된 모델 ID)과 답변 또는 실패 안내를 표시한다.
  - RAG 두 칸은 질문당 한 번 검색한 동일한 게시판 근거(게시글 제목·링크)를 사용하고, 그 근거 목록을 화면에 함께 표시한다.
  - 실패한 칸에만 "다시 시도" 버튼을 표시하며, 재시도는 그 칸만 다시 호출하고 같은 근거를 그대로 쓴다.
  - 비교 결과는 저장하지 않는다 (화면 표시만).

## 3. 동작 흐름

1. **요청:** 사용자가 게시판 상단의 "RAG 비교" 버튼으로 `GET /rag/compare` 화면을 열고, 질문을 입력해 "비교"를 누른다. 브라우저는 `POST /api/rag/compare {question}`을 보낸다. 실패한 칸의 "다시 시도"는 `POST /api/rag/compare/cell {question, model, rag, evidence}`를 보낸다. `model`은 `gpt` 또는 `gemini`, `rag`는 불리언, `evidence`는 처음 응답의 근거 식별자 목록(`post_id`·`chunk_no`·`revision`)이다.
2. **처리:**
   1. 기존 `text()`로 질문을 검증한다(빈 값·1000자 초과는 400).
   2. 비교 요청은 `rag.retrieve(question)`으로 **한 번만** 검색해 근거를 정한다. 재시도 요청은 검색하지 않고, 보낸 근거 식별자로 DB의 `posts.embedding.chunks`에서 청크 본문을 다시 읽는다. 브라우저가 보낸 본문은 받지 않는다. 글이 없거나 revision이 다르면 `rag_revision_changed`로 응답한다.
   3. 네 칸(GPT+RAG, GPT 단독, Gemini+RAG, Gemini 단독)을 스레드로 동시에 호출한다. 두 모델은 같은 지시문과 생성 설정을 쓰고, 근거를 넣는지만 다르다. 근거가 0건이어도 RAG 칸은 "검색된 근거 없음"을 전달하고 모델을 호출한다.
   4. 칸별로 실패를 따로 잡는다. 한 칸이 실패해도 나머지 칸의 결과는 유지한다. RAG 칸의 출처는 모델이 밝힌 `source_ids` 가운데 실제 근거에 있는 글만 남긴다.
   5. 결과는 DB에 저장하지 않는다.
3. **응답:** `{evidence: [{post_id, chunk_no, revision, title}], cells: [{model, model_name, rag, status, answer, sources, error}]}`를 돌려준다. 칸이 실패해도 HTTP 200이다. 화면은 상단에 검색 근거 목록(제목·글 링크)을, 아래에 2×2 칸을 표시한다. 각 칸에는 실제 모델명을 보이고, 단독 칸에는 "게시판 근거 없음 · 비교용"을 붙인다. 실패한 칸에만 오류 안내와 "다시 시도" 버튼을 둔다.

| 상황 | 기능 동작 | 사용자에게 보이는 결과 |
| --- | --- | --- |
| 정상 처리 | 한 번 검색한 근거로 네 칸을 동시에 호출한다 | 근거 목록과 네 칸의 모델명·답변·출처 |
| 결과 없음 (검색 근거 0건) | RAG 칸도 "근거 없음"을 전달하고 호출한다 | "검색된 게시판 근거가 없습니다" 안내, 네 칸의 답변 |
| 빈 질문·길이 초과 | 모델을 호출하지 않고 400을 돌려준다 | 입력 오류 안내, 칸을 그리지 않음 |
| 검색(임베딩) 실패 | 네 칸 모두 호출하지 않고 기존 `ModelError`를 돌려준다 | "검색에 실패했습니다" 안내, 다시 비교 가능 |
| 한 모델의 키·모델명 미설정 | 해당 모델의 두 칸만 `model_not_configured`로 실패 처리한다 | 그 두 칸에 "모델 설정 필요"와 다시 시도, 다른 칸은 정상 |
| 일부 칸 호출 실패 (시간 초과·형식 오류 등) | 그 칸만 실패로 표시하고 나머지는 유지한다 | 실패 칸에만 오류 안내와 "다시 시도" 버튼 |
| 다시 시도 | 그 칸 하나만 같은 질문·같은 근거로 다시 호출한다 | 그 칸만 갱신, 다른 칸은 그대로 |
| 다시 시도 중 근거 글이 수정·삭제됨 | 모델을 호출하지 않고 `rag_revision_changed`로 응답한다 | "게시글이 변경되었습니다. 다시 비교해 주세요" |

**세부 규칙**
- 칸 형식: `status`는 `ok`/`failed`, `error`는 성공 시 `null`, 실패 시 `{code, message}`(기존 API 오류 형식).
- 재시도 응답: `{cell: {...}}` (칸 객체 하나를 감쌈). 근거 목록은 다시 보내지 않는다.
- `rag_revision_changed`: 비교 API(`/api/rag/compare`, `/api/rag/compare/cell`)에서는 HTTP 409. 기존 `/api/rag/ask`는 503 그대로.
- 재시도 입력 검증(어기면 400 `invalid_input`, 검색·모델 호출 없음): `model`은 `gpt`·`gemini` 중 하나, `rag`는 불리언. `rag`가 true면 `evidence`는 0~4건 목록이고 각 항목은 `post_id`(기존 `validate_id`), `chunk_no`(0~127 정수), `revision`(1 이상 정수). `rag`가 false면 `evidence`는 무시한다.
- 모델 호출: `llm.generate_chat_json(provider, instructions, data, *, response_model)`(`provider`는 `'gpt'`/`'gemini'`). `_request`가 `base_url`과 키 이름을 인자로 받는다. GPT는 `https://api.openai.com/v1`, Gemini는 `https://generativelanguage.googleapis.com/v1beta/openai/`를 명시해 넘긴다. 기존 `generate_json`은 GPT 주소를 명시해 부르며 동작은 같다.
- Gemini 실제 호출 테스트는 `BOARD_TEST_OPENAI=1`과 `GEMINI_API_KEY`가 모두 있을 때만 실행한다.

### 3-1. 변경 범위

- **수정·추가 파일:**
  - `llm.py`: 공급자 선택(GPT=OpenAI 주소·`OPENAI_*`, Gemini=`https://generativelanguage.googleapis.com/v1beta/openai/`·`GEMINI_API_KEY`·`GEMINI_CHAT_MODEL`)과 `chat.completions` + `json_object` 호출 함수를 추가한다. 기존 `_request`에 `base_url`·키 이름 인자를 추가해 타임아웃·오류 코드 처리를 공유한다. 기존 `generate_json`(GPT, Responses API)은 바꾸지 않는다.
  - `rag.py`: 비교용 함수를 추가한다(근거 식별자로 청크를 다시 읽고 revision을 확인하는 함수, 근거 유무 두 가지 지시로 한 칸을 답하는 함수). 기존 `ask`·`answer_from_hits`는 바꾸지 않는다.
  - `app.py`: `GET /rag/compare`, `POST /api/rag/compare`, `POST /api/rag/compare/cell`을 추가한다.
  - `templates/rag_compare.html`, `static/rag_compare.js`(새 파일), `static/board.css`(칸 배치), `templates/board.html`("RAG 비교" 버튼)
  - `README.md`(API·설정), `tests/test_rag_compare.py`(새 파일)
- **API·데이터 변경:** 위의 API 3개를 추가한다. 환경 변수 `GEMINI_API_KEY`, `GEMINI_CHAT_MODEL`을 추가한다. DB 스키마는 바꾸지 않고, 비교 결과도 저장하지 않는다. 새 패키지는 없다.
- **선택한 방식과 이유:**
  - Gemini는 이미 설치된 `openai` SDK로 Google의 OpenAI 호환 주소를 호출한다. 새 의존성 없이 기존 오류 처리를 재사용할 수 있다. 대안인 `google-genai` SDK는 전용 기능이 이 기능에 필요하지 않아 고르지 않았다. 호환 주소가 Responses API를 지원하지 않으므로 공정한 비교를 위해 두 모델 모두 `chat.completions`로 맞춘다.
  - 재시도 근거는 식별자만 받고 서버가 DB에서 다시 읽는다. 브라우저가 보낸 본문을 모델에 넣으면 근거를 조작할 수 있고, 서버 메모리 캐시는 상태가 생기며 재시작하면 사라진다.
  - RAG 칸에는 모델이 밝힌 출처만, 화면 상단에는 검색된 근거 전체를 표시한다. 기존 `answer_from_hits`의 출처 검증 방식과 같다.
  - 위험: 비교 응답 시간은 가장 느린 칸에 맞춰지며 최대 약 20초(칸별 타임아웃)이다. Gemini 호환 주소의 `json_object` 지원은 실제 호출 테스트로 확인해야 한다.

## 4. 완료 기준과 검증

자동화 테스트의 파일이나 함수와 기대 동작을 기록한다. 실제 호출과 모의 응답을 구분한다.

| 테스트 상황 | 확인 방법 | 테스트 위치 (파일::함수) | 실제/모의 | 기대 결과 | 검증 이유 |
| --- | --- | --- | --- | --- | --- |
| 공급자별 호출 설정 | `llm.generate_chat_json('gpt'|'gemini', ..., response_model=...)`를 모의 SDK로 호출 | tests/test_rag_compare.py::test_generate_chat_json_uses_provider_settings | 모의 (OpenAI SDK) | GPT는 `https://api.openai.com/v1`·`OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`, Gemini는 Google 호환 주소·`GEMINI_API_KEY`·`GEMINI_CHAT_MODEL`, `chat.completions`에 `response_format={'type':'json_object'}`, 타임아웃 20초 이하, JSON 파싱·스키마 검증 결과 반환 | 공급자 주소·키 혼용, `json_object` 누락 |
| 공급자 키·모델명 미설정 | 네 설정을 하나씩 지우고 `generate_chat_json` 호출 | tests/test_rag_compare.py::test_generate_chat_json_missing_settings | 모의 | `ModelError('model_not_configured')`, SDK 생성 0회 | 설정 누락 시 빈 키로 외부 호출 |
| 비교 화면과 상단 버튼 | `GET /rag/compare`, `GET /` HTML 확인 | tests/test_rag_compare.py::test_compare_page_and_board_button | 실제 (테스트 DB) | 비교 화면 200 HTML, 게시판에 `RAG 비교`·`/rag/compare` 링크 | 화면 라우트·진입 버튼 누락 |
| 정상 처리: 근거 1건 있는 질문 | `POST /api/rag/compare` 후 `evidence`·`cells`와 임베딩 호출 기록 확인 | tests/test_rag_compare.py::test_four_cells_share_one_search | 모의 (SDK·임베딩, DB는 실제) | 200, 근거 `{post_id, chunk_no, revision, title}` 1건, 질문 임베딩 1회, 4칸 모두 `status=ok`·`error=null`·설정 모델명·답변, RAG 칸 출처는 실제 근거만(`99` 제외·중복 제거), 단독 칸 출처 없음 | 칸별 중복 검색, 칸 누락, 모델이 지어낸 출처 노출 |
| 두 모델의 지시문·생성 설정 동일 | 모의 SDK가 받은 `chat.completions.create` 인자와 생성 인자 비교 | tests/test_rag_compare.py::test_models_share_instructions_and_settings | 모의 | 같은 RAG 여부에서 GPT·Gemini 인자는 `model`만 다름, `json_object`, RAG·단독은 메시지가 다름, 두 공급자 주소 명시 | 불공정 비교, 공급자 주소 누락 |
| 네 칸 동시 호출 | 모의 호출에서 4개가 모일 때까지 대기(Barrier, 5초) | tests/test_rag_compare.py::test_cells_are_called_concurrently | 모의 | 4칸 모두 `ok` (순차 호출이면 대기가 깨져 칸이 실패) | 순차 호출로 응답 시간이 칸 수만큼 늘어남 |
| 비교 결과 미저장 | 요청 전후 모든 컬렉션 문서 수 비교 | tests/test_rag_compare.py::test_results_are_not_stored | 모의 | 문서 수 변화 없음 | 비교 결과가 DB에 쌓임 |
| 결과 없음 (검색 근거 0건) | 글 없는 DB에서 비교 요청 | tests/test_rag_compare.py::test_no_evidence_still_calls_every_cell | 모의 | 200, `evidence=[]`, 모델 호출 4회, 4칸 `ok`, 출처 없음 | 근거 0건일 때 RAG 칸 생략·오류 |
| 빈 질문·길이 초과·잘못된 형식 | 비교·재시도 API에 `None`, 숫자, 객체, `''`, 공백, 1001자 전송 | tests/test_rag_compare.py::test_invalid_question_calls_no_model | 모의 | 400 `invalid_input`, 검색·SDK 생성·모델 호출 0회 | 잘못된 입력이 모델 비용·500으로 이어짐 |
| 길이 경계 (1000자) | 1000자 질문으로 비교 요청 | tests/test_rag_compare.py::test_longest_question_is_accepted | 모의 | 200, 모델 호출 4회 | 경계값 1자 차이 오판 |
| 검색(임베딩) 실패 | 임베딩이 `ModelError('model_timeout')`를 던지게 함 | tests/test_rag_compare.py::test_search_failure_calls_no_model | 모의 | 503 `model_timeout`, 모델 호출 0회 | 검색 실패 후에도 칸 호출 |
| 한 모델의 키·모델명 미설정 | `GEMINI_API_KEY`·`GEMINI_CHAT_MODEL`·`OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`을 하나씩 제거 | tests/test_rag_compare.py::test_unconfigured_model_fails_only_its_cells | 모의 | 200, 해당 모델 두 칸만 `failed`·`error={code:'model_not_configured', message}`, 그 모델 호출 0회, 다른 두 칸 `ok` | 설정 누락이 전체 실패나 500으로 번짐 |
| 일부 칸 호출 실패 (시간 초과·형식 오류) | Gemini+RAG 칸만 `APITimeoutError` 또는 JSON 아닌 응답 | tests/test_rag_compare.py::test_one_cell_failure_keeps_other_cells | 모의 | 200, 그 칸만 `failed`·`{code, message}`(시간 초과는 `model_timeout`), 나머지 3칸 `ok`·답변 유지 | 한 칸 예외가 전체 응답을 실패시킴 |
| 다시 시도: 저장된 근거 사용 | 비교 뒤 근거 식별자에 조작한 `text`·`title`을 덧붙여 `POST /api/rag/compare/cell` (RAG 사용·미사용) | tests/test_rag_compare.py::test_retry_uses_stored_evidence_not_browser_text | 모의 | 200, 응답 키는 `cell`뿐, 재검색 0회, Gemini 해당 칸 1회만 호출, 모델 입력에 조작 문자열 없음, 칸 `ok`, RAG 칸 출처는 실제 글 | 브라우저가 보낸 근거로 답 조작, 재시도 때 전체 재호출 |
| 다시 시도 중 근거 글 수정·삭제 | 비교 뒤 글 수정, 글 삭제, 또는 revision을 1 올려 보냄 | tests/test_rag_compare.py::test_retry_after_evidence_change_returns_409 | 모의 | 409 `rag_revision_changed`, 모델 호출 0회 | 바뀐 글이나 없는 글로 답 생성 |
| 재시도 입력 검증 | `model`(다른 이름·대문자·None·숫자), `rag`(문자열·숫자·None), `evidence`(None·객체·문자열·5건), 항목(문자열, `post_id` 누락·`'0'`·`'01'`·숫자·문자·연산자 객체, `chunk_no` 누락·-1·128·문자열·실수·불리언, `revision` 누락·0·문자열·실수·불리언) | tests/test_rag_compare.py::test_retry_rejects_invalid_input | 모의 | 400 `invalid_input`, 검색·SDK 생성·모델 호출 0회 | 신뢰할 수 없는 입력이 DB 조회·모델 호출로 이어짐 |
| 근거 개수 경계 (0건·4건) | 색인 후 `rag=true`로 근거 0건, 4건(글 4개) 재시도 | tests/test_rag_compare.py::test_retry_accepts_evidence_count_boundary | 모의 | 200, 모델 1회 호출, 검색 0회, 칸 `ok`, 출처는 보낸 글 전부 | 허용 경계를 잘못 거부 |
| `chunk_no` 경계 (127) | 색인 후 `chunk_no=127`로 재시도 | tests/test_rag_compare.py::test_retry_accepts_chunk_no_127_format | 모의 | 400이 아님(200 또는 409), 검색 0회 | 허용 경계를 형식 오류로 거부 |
| `rag=false`이면 근거 무시 | `rag=false`에 `None`·문자열·5건·잘못된 항목 전송 | tests/test_rag_compare.py::test_retry_without_rag_ignores_evidence | 모의 | 200, Gemini 단독 1회 호출, 검색 0회, 출처 없음 | 단독 칸 재시도가 근거 형식 때문에 실패 |
| Gemini 호환 주소 `json_object` 지원 | `BOARD_TEST_OPENAI=1`과 `GEMINI_API_KEY`·`GEMINI_CHAT_MODEL` 설정 후 `llm.generate_chat_json('gemini', ...)` 실행 | tests/test_live_llm.py::test_provider_gemini_chat_json_object | 실제 (`BOARD_TEST_OPENAI=1`과 `GEMINI_API_KEY`가 모두 있어야 실행, 모델명이 없어도 건너뜀) | `{answer: '확인', count: 1}` 반환 | 호환 주소가 `json_object`를 지원하지 않는 위험(3-1) |

최종 검증 결과(1회차, 격리 MongoDB 127.0.0.1:27018): `python -m pytest tests/test_rag_compare.py tests/test_logs.py tests/test_live_llm.py -q -rs` 136 통과·0 실패·4 건너뜀(실제 호출 테스트, `BOARD_TEST_OPENAI=1`로 재실행 시 API 키 미설정으로 건너뜀), 전체 `python -m pytest -q -rs` 225 통과·0 실패·6 건너뜀(실제 호출 4, `BOARD_BROWSER_URL` 필요 브라우저 테스트 2).

### 4-1. 최종 검증 기록

검증 봇이 최종 검증마다 한 줄씩 추가한다. 실패 횟수는 이 표로 센다.

| 회차 | 날짜 | PR·커밋 | 판정 (머지 가능/수정 필요) | 이유 |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-14 | [`401b975`](https://github.com/Snoopykid/Week-16-notice-board/pull/1) (PR #1) | 머지 가능 | 승인 테스트 3개 파일과 명세서 1~4절이 기준본과 동일(`tests/test_logs.py` SHA256 `F2EDA953C826…` 일치), 4절 테스트 함수 모두 존재, conftest 변경 없음. 4절 모의 테스트 모두 통과, `test_provider_gemini_chat_json_object`는 `GEMINI_API_KEY` 미설정으로 건너뜀(허용) |

## 5. 유저 테스트 검증

사용자가 브라우저에서 따라 할 절차를 기록한다. 직접 확인한 결과에만 확인 완료를 표시한다.

| 테스트 상황 | 확인 방법 | 기대 결과 | 검증 이유 | 확인 완료 |
| --- | --- | --- | --- | --- |
| 정상 처리 | 서버 실행 후 게시판 상단 "RAG 비교" 클릭, "BFS에서 방문 체크를 큐에 넣을 때 하는 이유는?" 입력 후 "비교" | 상단에 근거 글 제목·링크, 2×2 네 칸에 실제 모델명과 답변, RAG 칸에 출처, 단독 칸에 "게시판 근거 없음 · 비교용", "다시 시도" 버튼 없음 | 화면 배치·모델명·근거 표시 누락 | [ ] |
| 근거 링크 | 상단 근거 목록의 글 제목 클릭 | 해당 게시글이 열림 | 근거 링크가 잘못된 글로 연결 | [ ] |
| 결과 없음 | 게시판과 무관한 질문(예: "오늘 점심 메뉴 추천해줘") 입력 후 "비교" | "검색된 게시판 근거가 없습니다" 안내와 네 칸 답변 | 근거 0건에서 빈 화면·오류 | [ ] |
| 빈 질문·길이 초과 | 빈칸(공백만)으로 "비교", 1001자 이상 붙여 넣고 "비교" | 입력 오류 안내, 칸을 그리지 않음 | 잘못된 입력이 모델 호출로 이어짐 | [ ] |
| 한 모델 설정 누락 | `.env`에서 `GEMINI_API_KEY`를 비우고 서버 재시작 후 비교 | Gemini 두 칸에 "모델 설정 필요"와 "다시 시도", GPT 두 칸은 정상 | 설정 누락이 전체 실패로 번짐 | [ ] |
| 다시 시도 | 위 상태에서 `GEMINI_API_KEY`를 되돌리고 서버 재시작 후 실패 칸의 "다시 시도" 클릭 | 그 칸만 답변으로 바뀌고 실제 모델명이 보이며, 다른 칸·근거 목록은 그대로 | 재시도가 전체를 다시 그리거나 다른 근거 사용 | [ ] |
| 다시 시도 중 근거 글 수정 | 칸 하나가 실패한 상태에서 다른 탭으로 근거 글을 수정한 뒤 "다시 시도" | "게시글이 변경되었습니다. 다시 비교해 주세요" | 바뀐 글로 답 생성 | [ ] |
| 검색 실패 | `.env`의 `OPENAI_API_KEY`를 잘못된 값으로 바꾸고 서버 재시작 후 비교 | "검색에 실패했습니다" 안내, 다시 비교 가능 | 검색 실패 후 화면이 멈추거나 칸이 그려짐 | [ ] |
| 결과 미저장 | 비교 후 새로고침 | 이전 비교 결과가 남지 않음 | 결과 저장·복원 오동작 | [ ] |
