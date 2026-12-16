# 기능 구현 명세서

## 1. 기능과 목적

- **기능명:** RAG 비교 (`/rag/compare`, 게시판 상단의 "RAG 비교" 버튼)
- **사용 상황:** 게시판 사용자가 같은 질문에 대해 모델(GPT·Gemini)과 RAG 사용 여부에 따라 답이 어떻게 달라지는지 보고 싶을 때, 비교 화면에서 질문을 한 번 보낸다. AI 도우미에서 할 수 있는 요청(게시글 검색, 의미 검색, 게시글·댓글 요약, 태그 추천, 중복 글 확인)을 이 화면에서도 똑같이 할 수 있다.
- **목적:** 게시판 근거를 넣은 답(RAG)과 넣지 않은 답을 두 모델에 대해 한 화면에서 나란히 비교해, RAG가 답의 정확성·근거성에 주는 효과와 모델 간 차이를 바로 확인한다.

## 2. 입력과 결과

- **실행 조건:** 비교 화면에서 질문을 입력하고 "비교" 버튼을 누른다. 질문은 비어 있으면 안 된다. 서버에 GPT·Gemini 키와 모델명이 설정되어 있어야 하며, 없는 모델의 칸은 실패로 표시한다. 현재 OpenAI만 연동되어 있으므로 Gemini 연동도 이 기능 범위에 포함한다.
- **입력:**
  - 질문 텍스트 (사용자 입력)
  - 칸 재시도 시: 재시도할 칸(모델 + RAG 사용 여부)과 처음 검색한 근거
- **결과:**
  - RAG 근거는 AI 도우미와 같은 방식으로 요청에 맞는 기존 게시판 데이터를 고른다. 질문에 게시글 번호나 링크가 있으면 의미 검색 대신 그 글의 본문과 댓글만 근거로 쓴다(예: "7번 게시글 요약해줘" → 7번 글). 없는 번호면 RAG 칸에 해당 글이 없다고 안내한다.
  - 게시판과 무관한 요청은 AI 도우미처럼 다시 물어보는 안내를 보인다.
  - 2×2 결과 4칸: GPT+RAG, GPT 단독, Gemini+RAG, Gemini 단독. 각 칸에 실제 모델명(예: 설정된 모델 ID)과 답변 또는 실패 안내를 표시한다.
  - RAG 두 칸은 질문당 한 번 검색한 동일한 게시판 근거(게시글 제목·링크)를 사용하고, 그 근거 목록을 화면에 함께 표시한다. 같은 글의 여러 조각이 잡혀도 목록에는 글마다 한 번만 보인다.
  - 실패한 칸에만 "다시 시도" 버튼을 표시하며, 재시도는 그 칸만 다시 호출하고 같은 근거를 그대로 쓴다.
  - 근거 부족·빈 답 표시:
    - RAG 칸에서 모델이 근거 부족을 표시하고 답이 비어 있으면 AI 도우미와 같은 안내 "게시판 글과 댓글에서 질문에 답할 충분한 근거를 찾지 못했습니다"를 보인다.
    - RAG 칸에서 모델이 근거 부족을 표시했지만 답이 있으면 그 답을 그대로 보이고 "근거 부족" 표시를 붙인다.
    - 근거 부족 표시 없이 답만 비어 있으면 실패 칸으로 바꾸지 않는다(성공 칸 유지, "다시 시도" 버튼 없음). RAG 칸은 위와 같은 안내를, 단독 칸은 "모델이 빈 답을 돌려줬습니다"를 보인다.
  - 비교 결과는 저장하지 않는다 (화면 표시만).
  - 이 변경은 현재 PR(how-to-song-rag-compare-run-logs)에 포함한다.

## 3. 동작 흐름

1. **요청:** 사용자가 게시판 상단의 "RAG 비교" 버튼으로 `GET /rag/compare` 화면을 열고, 요청을 입력해 "비교"를 누른다. 브라우저는 `POST /api/rag/compare {question}`을 보낸다. 실패한 칸의 "다시 시도"는 `POST /api/rag/compare/cell {question, model, rag, evidence}`를 보낸다. `model`은 `gpt` 또는 `gemini`, `rag`는 불리언, `evidence`는 처음 응답의 근거 식별자 목록이다.
2. **처리:**
   1. 기존 `text()`로 요청을 검증한다(빈 값·길이 초과는 400).
   2. **요청 종류 선택:** AI 도우미의 `chat_agent.select_tool`을 그대로 재사용해 질문당 한 번 고른다(정해진 형식은 규칙으로, 나머지는 GPT 도구 선택). 호출 전 `request_deadline`을 설정한다.
   3. **근거 수집:** AI 도우미와 같은 경로(MCP 도구와 `rag.retrieve`)로 한 번만 모은다. 실행은 `run_id`를 받아 `agent_runs`(모드 `compare`)·`agent_tool_calls`에 기록되어 `/logs`에서 보인다. 요청 종류별 근거는 다음과 같다.

      | 선택된 요청 | 근거 수집 | 근거 단위 |
      | --- | --- | --- |
      | `summarize_thread` (full) | MCP `get_post`로 그 글 원문 | 글 하나의 본문+댓글 |
      | `summarize_thread` (comments) | MCP `get_post`로 그 글 원문 | 글 하나의 댓글만 |
      | `search_posts` | MCP `search_posts` | 검색된 글 최대 10개 |
      | `semantic_search` | `rag.retrieve(question)` | 조각 최대 4개 |
      | `suggest_tags`, `check_duplicate` | 초안 제목·본문으로 `rag.retrieve` 후 서로 다른 글 최대 3개를 MCP `get_post` | 글 최대 3개의 본문+댓글 |
      | `clarify` | 수집하지 않음 | 없음 |

      MCP `summarize_thread`는 쓰지 않는다(내부에서 GPT로 요약까지 해 비교 대상이 오염된다). 게시글 번호·링크 판정은 AI 도우미의 `summary_post_id`를 그대로 쓴다.
   4. 네 칸(GPT+RAG, GPT 단독, Gemini+RAG, Gemini 단독)을 스레드로 동시에 호출한다. 네 칸 모두 같은 답변 형식(`answer`·`source_ids`·`insufficient_evidence`)을 쓰고, 태그 추천·중복 판단도 답변 문장에 담는다. 두 모델은 같은 지시문·생성 설정을 쓰고 근거를 넣는지만 다르다. 근거가 0건이어도 RAG 칸은 "검색된 근거 없음"을 전달하고 호출한다.
   5. 칸별로 실패를 따로 잡는다. RAG 칸의 출처는 모델이 밝힌 `source_ids` 중 실제 근거에 있는 글만 남긴다. 결과는 저장하지 않는다(실행 메타데이터만 기록).
3. **응답:** `{intent, notice, evidence: [...], cells: [...]}`. 화면 상단에 근거 목록(같은 글은 한 번만, 제목·글 링크), 아래에 2×2 칸을 표시한다. 각 칸에 실제 모델명을 보이고, 단독 칸에는 "게시판 근거 없음 · 비교용"을 붙인다. 실패한 칸에만 오류 안내와 "다시 시도" 버튼을 둔다.

| 상황 | 기능 동작 | 사용자에게 보이는 결과 |
| --- | --- | --- |
| 정상 처리 | 요청 종류를 고르고 근거를 한 번 모아 네 칸을 동시에 호출한다 | 근거 목록과 네 칸의 모델명·답변·출처 |
| 게시글 번호·링크가 있는 요청 ("7번 게시글 요약해줘") | 의미 검색 없이 그 글 원문만 근거로 쓴다 | 근거 목록에 7번 글 하나, RAG 칸은 그 글로 답변 |
| 없는 게시글 번호 | RAG 두 칸은 모델을 부르지 않고 단독 두 칸만 호출한다 | RAG 두 칸에 "N번 게시글이 없습니다"(다시 시도 없음), 단독 칸은 답변 |
| 게시판과 무관하거나 정보가 빠진 요청 (`clarify`) | 네 칸 모두 호출하지 않는다 | AI 도우미와 같은 다시 묻는 안내, 칸을 그리지 않음 |
| 검색 결과 없음 (근거 0건) | RAG 칸도 "근거 없음"을 전달하고 호출한다 | "검색된 게시판 근거가 없습니다" 안내, 네 칸의 답변 |
| 빈 요청·길이 초과 | 모델을 호출하지 않고 400을 돌려준다 | 입력 오류 안내, 칸을 그리지 않음 |
| 도구 선택 실패 (GPT 오류) | 근거를 정할 수 없으므로 요청 전체를 503으로 실패 처리한다 | "요청 종류를 정하지 못했습니다. 다시 비교해 주세요" |
| 근거 수집 실패 (MCP·검색 오류) | 네 칸 모두 호출하지 않고 오류를 돌려준다 | "근거를 모으지 못했습니다" 안내, 다시 비교 가능 |
| Gemini 키·모델명 미설정 | Gemini 두 칸만 `model_not_configured`로 실패 처리한다 | 그 두 칸에 "모델 설정 필요"와 다시 시도, GPT 칸은 정상 |
| GPT 키·모델명 미설정 | 도구 선택(`select_tool`)이 GPT 설정을 쓰므로 도구 선택 실패로 보고 요청 전체를 503으로 실패 처리한다(주인님 결정 2026-12-14) | "요청 종류를 정하지 못했습니다. 다시 비교해 주세요", 칸을 그리지 않음 |
| RAG 칸, 모델이 근거 부족 표시 + 빈 답 | `compare_cell`이 `answer`를 `INSUFFICIENT_ANSWER`로 바꾸고 `insufficient_evidence: true`, `status: ok` | "게시판 글과 댓글에서 질문에 답할 충분한 근거를 찾지 못했습니다"와 "근거 부족" 표시, 다시 시도 없음 |
| RAG 칸, 모델이 근거 부족 표시 + 답 있음 | 답을 그대로 두고 `insufficient_evidence: true`, `status: ok` | 모델 답과 "근거 부족" 표시 |
| 근거 부족 표시 없이 빈 답 | 실패로 바꾸지 않는다(`status: ok`, `insufficient_evidence: false`). RAG 칸은 `answer`를 `INSUFFICIENT_ANSWER`로, 단독 칸은 "모델이 빈 답을 돌려줬습니다"로 바꾼다 | 해당 안내 문구, 다시 시도 없음 |
| 일부 칸 호출 실패 (시간 초과·형식 오류 등) | 그 칸만 실패로 표시하고 나머지는 유지한다 | 실패 칸에만 오류 안내와 "다시 시도" 버튼 |
| 다시 시도 | 그 칸 하나만 같은 요청·같은 근거로 다시 호출한다(도구 선택·근거 수집 없음) | 그 칸만 갱신, 다른 칸은 그대로 |
| 다시 시도 중 근거 글이 수정·삭제됨 | 모델을 호출하지 않고 `rag_revision_changed`(409)로 응답한다 | "게시글이 변경되었습니다. 다시 비교해 주세요" |

**세부 규칙**
- 응답 형식: `intent`는 선택된 요청 종류, `notice`는 clarify·없는 번호 안내(없으면 `null`). `evidence` 항목은 `{post_id, revision, chunk_no, scope, title}`이며 `chunk_no`가 `null`이면 글 전체, `scope`는 `full`/`comments`(조각이면 `full`).
- 칸 형식: `status`는 `ok`/`failed`, `error`는 성공 시 `null`, 실패 시 `{code, message}`. 없는 번호의 RAG 칸은 `status: ok`, `answer`에 안내 문구, 모델 미호출. 칸에 `insufficient_evidence`(불리언)를 둔다: RAG 칸은 모델이 돌려준 값, 단독 칸·실패 칸·없는 번호 칸은 `false`. 근거 부족·빈 답 안내 문구는 서버(`compare_cell`)가 `answer`에 넣고, 화면은 `answer`를 그대로 그리며 `insufficient_evidence`가 true면 "근거 부족" 표시만 붙인다. 재시도(`/api/rag/compare/cell`)도 같은 `compare_cell`을 거치므로 같은 규칙이 적용된다.
- 재시도 응답: `{cell: {...}}`. 근거 목록은 다시 보내지 않는다.
- `rag_revision_changed`: 비교 API에서는 HTTP 409. 기존 `/api/rag/ask`는 503 그대로.
- 재시도 입력 검증(어기면 400 `invalid_input`, 검색·모델 호출 없음): `model`은 `gpt`·`gemini`, `rag`는 불리언. `rag`가 true면 `evidence`는 0~10건 목록이고 각 항목은 `post_id`(기존 `validate_id`), `revision`(1 이상 정수), `chunk_no`(`null` 또는 0~127 정수), `scope`(`full`/`comments`, 조각이면 `full`만). `rag`가 false면 `evidence`는 무시한다. 서버는 식별자로 DB에서 원문(조각 본문 또는 글 본문·댓글)을 다시 읽고, 브라우저가 보낸 본문은 받지 않는다.
- 모델 호출: `llm.generate_chat_json(provider, instructions, data, *, response_model)`(`provider`는 `'gpt'`/`'gemini'`). `_request`가 `base_url`과 키 이름을 인자로 받는다. GPT는 `https://api.openai.com/v1`, Gemini는 `https://generativelanguage.googleapis.com/v1beta/openai/`.
- Gemini 실제 호출 테스트는 `BOARD_TEST_OPENAI=1`과 `GEMINI_API_KEY`가 모두 있을 때만 실행한다.

### 3-1. 변경 범위

- **수정·추가 파일:**
  - `chat_agent.py`: 근거 수집 부분을 함수로 꺼내 비교에서 재사용한다(`select_tool`·`summary_post_id`는 그대로 사용). AI 도우미의 동작과 기록 방식은 바뀌지 않아야 한다.
  - `rag.py`: `compare`가 의미 검색 대신 위 근거 수집 결과를 받는다. `read_compare_evidence`를 새 식별자 형식(글 전체·조각, scope, 최대 10건)으로 바꾼다. `compare_cell`은 글 단위 근거(본문·댓글)도 받고, 근거 부족·빈 답 규칙(`INSUFFICIENT_ANSWER` 재사용)과 `insufficient_evidence` 필드를 넣는다.
  - `app.py`: `/api/rag/compare`가 MCP 클라이언트와 DB를 넘겨 실행을 기록한다. clarify·도구 선택 실패 응답을 추가한다.
  - `llm.py`: 이전 설계 그대로(공급자 선택과 `generate_chat_json`).
  - `static/rag_compare.js`·`templates/rag_compare.html`: `notice` 표시, 근거 목록 글 단위 중복 제거, 새 식별자로 재시도, 없는 번호 칸의 다시 시도 숨김, `renderCell`에서 `insufficient_evidence`가 true면 "근거 부족" 표시.
  - `README.md`, `tests/test_rag_compare.py`(재시도 식별자 형식 변경에 맞춰 수정)
- **API·데이터 변경:** `/api/rag/compare` 응답에 `intent`·`notice`를 추가하고 `evidence` 항목 형식을 `{post_id, revision, chunk_no|null, scope, title}`로 바꾼다. `/api/rag/compare/cell`의 `evidence` 검증을 위 규칙으로 바꾼다. 칸 객체에 `insufficient_evidence`(불리언)를 추가한다(비교·재시도 응답 공통). `agent_runs.mode`에 `compare` 값이 추가된다(스키마 변경 없음). 새 패키지는 없다.
- **선택한 방식과 이유:**
  - 요청 종류 선택과 근거 수집은 AI 도우미 코드를 재사용한다. 1·2절이 "AI 도우미와 같은 방식"을 요구하고, 이미 검증된 경로다. 대안인 DB 직접 조회는 단순하지만 방식이 갈라지고 실행 로그에 남지 않는다.
  - 요약 요청에 MCP `summarize_thread` 대신 `get_post` 원문을 쓴다. 내부 GPT 요약이 근거에 섞이면 두 모델 비교가 공정하지 않다.
  - 네 칸이 같은 답변 형식을 쓴다. 요청 종류별 형식을 두면 화면과 테스트가 종류 수만큼 늘어난다.
  - 도구 선택 실패(GPT 키·모델명 미설정 포함) 시 의미 검색으로 대신 처리하지 않는다. 그렇게 하면 "7번 글"이 다른 글로 잡히는 이번 버그가 조용히 재발한다.
  - Gemini는 이미 설치된 `openai` SDK로 OpenAI 호환 주소를 호출한다(이전 결정 유지).
  - 위험: 도구 선택 GPT 호출 1회가 늘어 응답이 몇 초 길어진다. 재시도 식별자 형식이 바뀌어 기존 4절 테스트와 구현을 고쳐야 한다. `chat_agent` 리팩터링이 AI 도우미 동작을 바꾸지 않는지 기존 `tests/test_chat.py`로 확인해야 한다.

## 4. 완료 기준과 검증

자동화 테스트의 파일이나 함수와 기대 동작을 기록한다. 실제 호출과 모의 응답을 구분한다.

| 테스트 상황 | 확인 방법 | 테스트 위치 (파일::함수) | 실제/모의 | 기대 결과 | 검증 이유 |
| --- | --- | --- | --- | --- | --- |
| 공급자별 호출 설정 | `llm.generate_chat_json('gpt'|'gemini', ..., response_model=...)`를 모의 SDK로 호출 | tests/test_rag_compare.py::test_generate_chat_json_uses_provider_settings | 모의 (OpenAI SDK) | GPT는 `https://api.openai.com/v1`·`OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`, Gemini는 Google 호환 주소·`GEMINI_API_KEY`·`GEMINI_CHAT_MODEL`, `chat.completions`에 `response_format={'type':'json_object'}`, 타임아웃 20초 이하, JSON 파싱·스키마 검증 결과 반환 | 공급자 주소·키 혼용, `json_object` 누락 |
| 공급자 키·모델명 미설정 | 네 설정을 하나씩 지우고 `generate_chat_json` 호출 | tests/test_rag_compare.py::test_generate_chat_json_missing_settings | 모의 | `ModelError('model_not_configured')`, SDK 생성 0회 | 설정 누락 시 빈 키로 외부 호출 |
| 비교 화면과 상단 버튼 | `GET /rag/compare`, `GET /` HTML 확인 | tests/test_rag_compare.py::test_compare_page_and_board_button | 실제 (테스트 DB) | 비교 화면 200 HTML, 게시판에 `RAG 비교`·`/rag/compare` 링크 | 화면 라우트·진입 버튼 누락 |
| 정상 처리: 의미 검색 근거 1건 | 도구 선택을 `semantic_search`로 모의하고 `POST /api/rag/compare` 후 응답과 호출 기록 확인 | tests/test_rag_compare.py::test_four_cells_share_one_search | 모의 (SDK·임베딩·도구 선택 모델, DB는 실제) | 200, `intent`는 의미 검색, `notice=null`, 근거 `{post_id, revision, chunk_no: 0, scope: 'full', title}` 1건, 도구 선택 1회, `rag.retrieve(question)` 1회, 4칸 모두 `ok`·설정 모델명·답변, RAG 칸 출처는 실제 근거만(`99` 제외), 단독 칸 출처 없음 | 칸별 중복 검색, 칸 누락, 모델이 지어낸 출처 노출 |
| 게시글 번호·링크가 있는 요청 (회귀) | 시드 32개 글에서 7번 글만 표식 본문·댓글로 바꾸고 "7번 게시글 요약해줘", "…/#post/7 요약해줘" 전송(도구 선택은 `summarize_thread` 7·full) | tests/test_rag_compare.py::test_numbered_post_uses_only_that_post | 모의 (SDK·도구 선택 모델, DB·MCP는 실제) | 200, 근거는 `{post_id: '7', revision, chunk_no: null, scope: 'full', title}` 하나, `rag.retrieve`·임베딩 0회, MCP는 `get_post` 7번 1회, RAG 칸 입력에 7번 본문·댓글이 있고 다른 31개 글 본문은 없음, RAG 칸 출처 7번만 | "7번 게시글 요약"에 다른 글 조각 4개가 근거로 잡힌 버그 재발 |
| 댓글 요약 (`scope: comments`) | "7번 글 댓글만 요약해줘" 전송 | tests/test_rag_compare.py::test_comment_summary_uses_comments_only | 모의 (SDK, DB·MCP는 실제) | 200, 도구 선택 모델 호출 0회(규칙), 근거 `{post_id: '7', chunk_no: null, scope: 'comments'}` 하나, 검색·임베딩 0회, RAG 칸 입력에 댓글은 있고 본문은 없음 | 댓글 요약에 본문이 섞이거나 의미 검색으로 빠짐 |
| 없는 게시글 번호 | "99번 게시글 요약해줘" 전송(도구 선택 `summarize_thread` 99) | tests/test_rag_compare.py::test_missing_post_number_skips_rag_cells | 모의 (DB·MCP는 실제) | 200, `evidence=[]`, `notice`에 "99번 게시글이 없습니다", 모델 호출은 단독 두 칸만, RAG 두 칸 `status=ok`·`error=null`·답변에 안내 문구·출처 없음, 검색 0회 | 없는 글을 다른 글로 대신하거나 RAG 칸이 실패·재시도로 표시됨 |
| 게시판과 무관하거나 정보가 빠진 요청 (`clarify`) | 도구 선택이 `clarify`(intent·post·draft)이거나, 고른 글 번호가 메시지에 없거나, 초안이 메시지에 없을 때 비교 요청 | tests/test_rag_compare.py::test_clarify_calls_no_cell | 모의 | 200, `notice`는 AI 도우미와 같은 문구(`POST_PROMPT`·`DRAFT_PROMPT`·의도 안내), `evidence=[]`, 칸 없음, SDK·검색·임베딩·MCP 호출 0회 | 무관한 요청에 칸 4개를 호출해 비용 낭비, AI 도우미와 다른 안내 |
| 도구 선택 실패 | 도구 선택 모델이 `OpenAIError`, 도구 없음, 알 수 없는 도구를 돌려줌 | tests/test_rag_compare.py::test_tool_selection_failure_returns_503 | 모의 | 503과 오류 코드, 도구 선택 1회, 칸·검색·임베딩·MCP 호출 0회 | 도구 선택 실패를 의미 검색으로 대신해 번호 요청 버그가 조용히 재발 |
| 게시글 검색 요청 (`search_posts`) | 제목에 같은 검색어가 있는 글 11개를 만들고 도구 선택 `search_posts`로 비교 | tests/test_rag_compare.py::test_search_posts_evidence_is_up_to_ten_posts | 모의 (DB·MCP는 실제) | 200, 근거는 서로 다른 글 10개, 모두 `chunk_no: null`·`scope: 'full'`, 검색·임베딩 0회, MCP `search_posts` 1회, 칸 4개 호출 | 검색 요청이 의미 검색으로 바뀌거나 개수 제한 누락 |
| 태그 추천·중복 확인 요청 | 글 5개를 만들고 도구 선택 `suggest_tags`/`check_duplicate`(초안 제목·본문)로 비교 | tests/test_rag_compare.py::test_draft_request_evidence_is_up_to_three_posts | 모의 (임베딩, DB·MCP는 실제) | 200, `rag.retrieve("제목\n본문")` 1회, 근거는 서로 다른 글 3개(`chunk_no: null`, `full`), MCP 기록은 그 3개 글의 `get_post`뿐(`suggest_tags`·`summarize_thread` 없음), 칸 4개 호출 | 초안 요청이 질문 전체로 검색되거나 MCP 내부 GPT 결과가 근거에 섞임 |
| 두 모델의 지시문·생성 설정 동일 | 모의 SDK가 받은 `chat.completions.create` 인자와 생성 인자 비교 | tests/test_rag_compare.py::test_models_share_instructions_and_settings | 모의 | 같은 RAG 여부에서 GPT·Gemini 인자는 `model`만 다름, `json_object`, RAG·단독은 메시지가 다름, 두 공급자 주소 명시 | 불공정 비교, 공급자 주소 누락 |
| 네 칸 동시 호출 | 모의 호출에서 4개가 모일 때까지 대기(Barrier, 5초) | tests/test_rag_compare.py::test_cells_are_called_concurrently | 모의 | 4칸 모두 `ok` (순차 호출이면 대기가 깨져 칸이 실패) | 순차 호출로 응답 시간이 칸 수만큼 늘어남 |
| 비교 결과 미저장 (실행 메타데이터만 기록) | 요청 전후 모든 컬렉션 문서 수와 로그 내용 비교 | tests/test_rag_compare.py::test_results_are_not_stored | 모의 | 로그 컬렉션(`agent_runs`·`agent_tool_calls`·`mcp_tool_calls`) 밖의 문서 수 변화 없음, `agent_runs` 1건 증가, 로그에 질문·답변 문자열 없음 | 비교 결과가 DB에 쌓이거나 질문·답변이 로그에 남음 |
| 실행 기록 (`mode=compare`) | 7번 글 요약 비교 뒤 `agent_runs`·`agent_tool_calls`·`mcp_tool_calls`와 `/logs?run=` 확인 | tests/test_rag_compare.py::test_compare_run_is_logged | 모의 (DB·MCP는 실제) | `agent_runs` 1건 `mode='compare'`·요약 intent·`status='ok'`, MCP 기록은 같은 `run_id`의 `get_post` 7번, `tool_count`가 `agent_tool_calls` 수와 같음, 로그 상세 화면에 `compare`·`get_post` | 비교 실행이 `/logs`에서 보이지 않음 |
| 결과 없음 (검색 근거 0건) | 글 없는 DB에서 비교 요청 | tests/test_rag_compare.py::test_no_evidence_still_calls_every_cell | 모의 | 200, `evidence=[]`, 모델 호출 4회, 4칸 `ok`, 출처 없음 | 근거 0건일 때 RAG 칸 생략·오류 |
| 빈 질문·길이 초과·잘못된 형식 | 비교·재시도 API에 `None`, 숫자, 객체, `''`, 공백, 1001자 전송 | tests/test_rag_compare.py::test_invalid_question_calls_no_model | 모의 | 400 `invalid_input`, 도구 선택·검색·임베딩·SDK 생성·모델 호출 0회 | 잘못된 입력이 모델 비용·500으로 이어짐 |
| 길이 경계 (1000자) | 1000자 질문으로 비교 요청 | tests/test_rag_compare.py::test_longest_question_is_accepted | 모의 | 200, 모델 호출 4회 | 경계값 1자 차이 오판 |
| 근거 수집 실패 (MCP·검색 오류) | 임베딩이 `ModelError('model_timeout')`, MCP `get_post`·`search_posts`가 `database_error`를 돌려줌 | tests/test_rag_compare.py::test_evidence_failure_calls_no_model | 모의 | 5xx와 오류 코드, 칸 없음, 모델 호출 0회 | 근거 없이 RAG 칸을 호출해 단독 답과 구분되지 않음 |
| Gemini 키·모델명 미설정 | `GEMINI_API_KEY`·`GEMINI_CHAT_MODEL`을 하나씩 제거 | tests/test_rag_compare.py::test_unconfigured_model_fails_only_its_cells | 모의 | 200, Gemini 두 칸만 `failed`·`error={code:'model_not_configured', message}`, Gemini 호출 0회, GPT 두 칸 `ok` | 설정 누락이 전체 실패나 500으로 번짐 |
| GPT 키·모델명 미설정 (주인님 결정 2026-12-14: 도구 선택이 GPT 설정을 쓰므로 도구 선택 실패로 처리) | `OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`을 하나씩 제거 | tests/test_rag_compare.py::test_unconfigured_gpt_fails_tool_selection | 모의 | 503과 오류 코드, 칸 없음, 칸·검색·임베딩·MCP 호출 0회 | GPT 설정 누락을 의미 검색이나 일부 칸으로 대신해 번호 요청 버그가 조용히 재발 |
| 일부 칸 호출 실패 (시간 초과·형식 오류) | Gemini+RAG 칸만 `APITimeoutError` 또는 JSON 아닌 응답 | tests/test_rag_compare.py::test_one_cell_failure_keeps_other_cells | 모의 | 200, 그 칸만 `failed`·`{code, message}`(시간 초과는 `model_timeout`), 나머지 3칸 `ok`·답변 유지 | 한 칸 예외가 전체 응답을 실패시킴 |
| 다시 시도: 저장된 조각 근거 사용 | 비교 뒤 근거 식별자에 조작한 `text`·`title`을 덧붙여 `POST /api/rag/compare/cell` (RAG 사용·미사용) | tests/test_rag_compare.py::test_retry_uses_stored_evidence_not_browser_text | 모의 | 200, 응답 키는 `cell`뿐, 도구 선택·재검색 0회, Gemini 해당 칸 1회만 호출, 모델 입력에 조작 문자열 없음, 칸 `ok`, RAG 칸 출처는 실제 글 | 브라우저가 보낸 근거로 답 조작, 재시도 때 전체 재호출 |
| 다시 시도: 글 단위 근거 사용 | 본문·댓글이 있는 글을 `{chunk_no: null, scope: full|comments}`와 조작한 `text`로 재시도 | tests/test_rag_compare.py::test_retry_reads_whole_post_evidence | 모의 (DB는 실제) | 200, GPT+RAG 1회 호출, 입력에 DB의 댓글이 있고 조작 문자열 없음, 본문은 `full`일 때만 있음, 검색·임베딩·도구 선택 0회, 출처는 그 글 | 글 단위 근거를 재시도에서 못 읽거나 댓글 범위를 어김 |
| 다시 시도 중 근거 글 수정·삭제 | 조각 근거와 글 단위 근거 각각, 비교 뒤 글 수정·삭제 또는 revision을 1 올려 보냄 | tests/test_rag_compare.py::test_retry_after_evidence_change_returns_409 | 모의 | 409 `rag_revision_changed`, 모델 호출 0회 | 바뀐 글이나 없는 글로 답 생성 |
| 재시도 입력 검증 | `model`(다른 이름·대문자·None·숫자), `rag`(문자열·숫자·None), `evidence`(None·객체·문자열·11건), 항목(문자열, `post_id` 누락·`'0'`·`'01'`·숫자·문자·연산자 객체, `chunk_no` -1·128·문자열·실수·불리언, `revision` 누락·0·문자열·실수·불리언, `scope` 누락·None·`body`·`FULL`·목록, 조각인데 `comments`) | tests/test_rag_compare.py::test_retry_rejects_invalid_input | 모의 | 400 `invalid_input`, 도구 선택·검색·임베딩·SDK 생성·모델 호출 0회 | 신뢰할 수 없는 입력이 DB 조회·모델 호출로 이어짐 |
| 근거 개수 경계 (0건·10건) | 색인 후 `rag=true`로 근거 0건, 10건(글 10개 조각) 재시도 | tests/test_rag_compare.py::test_retry_accepts_evidence_count_boundary | 모의 | 200, 모델 1회 호출, 검색 0회, 칸 `ok`, 출처는 보낸 글 전부 | 허용 경계를 잘못 거부 |
| `chunk_no` 경계 (127) | 색인 후 `chunk_no=127`·`scope=full`로 재시도 | tests/test_rag_compare.py::test_retry_accepts_chunk_no_127_format | 모의 | 400이 아님(200 또는 409), 검색 0회 | 허용 경계를 형식 오류로 거부 |
| `rag=false`이면 근거 무시 | `rag=false`에 `None`·문자열·11건·잘못된 항목 전송 | tests/test_rag_compare.py::test_retry_without_rag_ignores_evidence | 모의 | 200, Gemini 단독 1회 호출, 검색 0회, 출처 없음 | 단독 칸 재시도가 근거 형식 때문에 실패 |
| 화면: 근거 목록 글 단위 중복 제거·`notice` 표시 | Playwright(Chrome)로 비교 화면을 열고 API 응답을 모의: 7번 글 조각 2개+8번 글 근거와 GPT+RAG 실패 칸, 다음 비교는 `clarify` 응답 | tests/test_rag_compare.py::test_compare_page_dedups_evidence_and_shows_notice | 모의 (API 응답, Chrome 없으면 건너뜀) | 근거 링크는 7번·8번 2개, "다시 시도" 요청의 `evidence`는 세 항목 모두 `{post_id, revision, chunk_no, scope}`, `clarify`면 `notice` 문구가 보이고 카드 4개는 빈 카드로 남음(`aria-busy`·`.cell-placeholder` 없음) | 같은 글이 여러 번 보이거나 재시도 식별자에서 `scope`가 빠짐, 안내 없이 빈 화면 |
| AI 도우미 동작 유지 | 도구별(의미 검색·글 검색·채팅 요약·요약 모드·태그 추천·중복 확인) 실행 후 MCP 호출, 단계 기록, `agent_runs` 확인 | tests/test_chat.py::test_chat_tools_and_run_record_are_unchanged | 모의 (MCP·모델·DB) | 결과 `status=ok`·intent(question/summary/writing/duplicate), 요약은 여전히 MCP `summarize_thread`, 단계 도구 순서와 `run_id` 일치, `agent_runs` 1건의 `mode`(chat/summary)·intent·`tool_count`·`failure_codes=[]` | `chat_agent` 근거 수집 리팩터링이 AI 도우미 경로·기록을 바꿈(3-1 위험) |
| 근거 부족·빈 답은 성공 칸 유지 | 모의 모델이 한 칸만 지정한 `answer`·`insufficient_evidence`를 돌려주게 하고 `POST /api/rag/compare`. 경우: RAG 칸 표시 true+빈 답·공백, 표시 true+답 있음, 표시 false+빈 답·공백, 단독 칸 표시 true/false+빈 답, Gemini+RAG `APITimeoutError` 실패 칸, "99번 게시글 요약해줘"의 없는 번호 RAG 칸 | tests/test_rag_compare.py::test_insufficient_and_empty_answers_stay_ok_cells (parametrize: rag-flagged-empty, rag-flagged-blank, rag-flagged-with-answer, rag-unflagged-empty, rag-unflagged-blank, solo-flagged-empty, solo-unflagged-blank, failed-cell, missing-post-rag-cell) | 모의 (SDK·임베딩·도구 선택 모델, DB·MCP는 실제) | 200, 모든 칸에 `insufficient_evidence` 키. RAG 칸 빈 답은 `status=ok`·`error=null`·`answer == rag.INSUFFICIENT_ANSWER`·`insufficient_evidence`는 모델 값, 표시 true+답 있음은 strip한 답 그대로·true, 단독 칸 빈 답은 `status=ok`·"모델이 빈 답을 돌려줬습니다"·false, 정상 답 칸·실패 칸(`model_timeout`)·없는 번호 RAG 칸은 false | A* 질문에서 Gemini+RAG 칸이 빈 채로 보인 버그 재발, 빈 답이 실패·재시도 칸으로 바뀜, `insufficient_evidence` 키 누락 |
| 다시 시도에도 근거 부족·빈 답 규칙 적용 | 위 7가지 모델 응답 경우마다 `POST /api/rag/compare/cell`(RAG 칸은 비교에서 받은 근거, 단독 칸은 `[]`) | tests/test_rag_compare.py::test_retry_applies_insufficient_and_empty_rules (parametrize: 위 rag-*·solo-* 7가지) | 모의 (DB는 실제) | 200, 응답 키는 `cell`뿐, 해당 칸 1회 호출, 칸의 `status`·`error`·`answer`·`insufficient_evidence`가 비교 API와 같은 규칙 | A* 질문에서 Gemini+RAG 칸이 빈 채로 보인 버그 재발(재시도 경로), 재시도만 규칙이 빠짐 |
| 화면: "근거 부족" 표시 | Playwright(Chrome)로 비교 화면을 열고 API 응답을 모의: GPT+RAG `INSUFFICIENT_ANSWER`·true, Gemini+RAG 답·true, 단독 두 칸 false(하나는 "모델이 빈 답을 돌려줬습니다") | tests/test_rag_compare.py::test_compare_page_marks_insufficient_evidence | 모의 (API 응답, Chrome 없으면 건너뜀) | 네 칸 모두 `answer` 본문이 보임, true 칸에만 "근거 부족" 표시, false 칸에는 없음, "다시 시도" 버튼 없음 | A* 질문에서 Gemini+RAG 칸이 빈 채로 보인 버그 재발, 근거 부족 답을 근거 있는 답과 구분하지 못함 |
| Gemini 호환 주소 `json_object` 지원 | `BOARD_TEST_OPENAI=1`과 `GEMINI_API_KEY`·`GEMINI_CHAT_MODEL` 설정 후 `llm.generate_chat_json('gemini', ...)` 실행 | tests/test_live_llm.py::test_provider_gemini_chat_json_object | 실제 (`BOARD_TEST_OPENAI=1`과 `GEMINI_API_KEY`가 모두 있어야 실행, 모델명이 없어도 건너뜀) | `{answer: '확인', count: 1}` 반환 | 호환 주소가 `json_object`를 지원하지 않는 위험(3-1) |

최종 검증 결과(3회차, `8fa80d1`, 격리 MongoDB 127.0.0.1:27018): 머지 가능. 4절 대상 `python -m pytest tests/test_rag_compare.py tests/test_chat.py tests/test_logs.py tests/test_live_llm.py -q -rs` 215 통과·0 실패·4 건너뜀(실제 호출, `BOARD_TEST_OPENAI` 미설정), 전체 `python -m pytest -q -rs` 277 통과·0 실패·6 건너뜀(실제 호출 4, `BOARD_BROWSER_URL` 필요 브라우저 2), `tests/test_rag_compare.py` 3회 반복 각 119 통과, `BOARD_TEST_OPENAI=1`로 `tests/test_live_llm.py -k 'provider or live_rag'` 4 통과.

### 4-1. 최종 검증 기록

검증 봇이 최종 검증마다 한 줄씩 추가한다. 실패 횟수는 이 표로 센다.

| 회차 | 날짜 | PR·커밋 | 판정 (머지 가능/수정 필요) | 이유 |
| --- | --- | --- | --- | --- |
| 1 | [YYYY-MM-DD] | [링크 또는 SHA] | [판정] | [실패한 테스트·약해진 테스트 등] |
| 2 | 2026-12-14 | [PR #1](https://github.com/Snoopykid/Week-16-notice-board/pull/1) `da8dabc` | 머지 가능 | 승인 기준 `0bffa09` 대비 `tests/`·`conftest.py` 변경 없음, 명세서 1~3-1은 `16326a9` 이후 변경 없고 4절은 `0bffa09`와 같음, 4절 표의 31개 테스트 함수 모두 존재. 4절 대상 198 통과·4 건너뜀(실제 호출), 전체 260 통과·6 건너뜀(실제 호출 4, 브라우저 2), `test_rag_compare.py` 3회 반복 각 102 통과(불안정 실패 재현 안 됨), 실제 호출 `-k 'provider or live_rag'` 4 통과 |
| 3 | 2026-12-14 | [PR #1](https://github.com/Snoopykid/Week-16-notice-board/pull/1) `8fa80d1` | 머지 가능 | 승인 기준 `0c01ab1` 대비 `tests/`·`conftest.py` 변경 없음(변경은 `rag.py`·`static/rag_compare.js`뿐), 명세서 1~3-1은 `cb8cbab` 이후 변경 없고 4절은 `0c01ab1`과 같음, `run-logs.md` 변경 없음, 4절 표의 34개 테스트 함수 모두 존재. 4절 대상 215 통과·4 건너뜀(실제 호출), 전체 277 통과·6 건너뜀(실제 호출 4, 브라우저 2), 이번 대상 3개 테스트(parametrize 포함 17건) 모두 통과하고 화면 테스트는 Chrome으로 실행됨, `test_rag_compare.py` 3회 반복 각 119 통과(불안정 실패 재현 안 됨), 실제 호출 `-k 'provider or live_rag'` 4 통과 |

## 5. 유저 테스트 검증

사용자가 브라우저에서 따라 할 절차를 기록한다. 직접 확인한 결과에만 확인 완료를 표시한다.

| 테스트 상황 | 확인 방법 | 기대 결과 | 검증 이유 | 확인 완료 |
| --- | --- | --- | --- | --- |
| 정상 처리 | 서버 실행 후 게시판 상단 "RAG 비교" 클릭, "BFS에서 방문 체크를 큐에 넣을 때 하는 이유는?" 입력 후 "비교" | 상단에 근거 글 제목·링크(같은 글은 한 번만), 2×2 네 칸에 실제 모델명과 답변, RAG 칸에 출처, 단독 칸에 "게시판 근거 없음 · 비교용", "다시 시도" 버튼 없음 | 화면 배치·모델명·근거 표시 누락, 같은 글 중복 표시 | [x] |
| 근거 링크 | 상단 근거 목록의 글 제목 클릭 | 해당 게시글이 열림 | 근거 링크가 잘못된 글로 연결 | [x] |
| 게시글 번호 요약 | "7번 게시글 요약해줘" 입력 후 "비교" | 근거 목록에 7번 글 하나만, RAG 칸은 7번 글 내용으로 요약하고 출처는 7번 글 | 다른 글 조각이 근거로 잡히는 버그 재발 | [x] (검증 봇 확인) |
| 게시글 링크 요약 | 게시판에서 7번 글을 연 주소(`…/#post/7`)를 붙여 "…/#post/7 요약해줘" 입력 후 "비교" | 근거 목록에 7번 글 하나만 | 링크 형식에서 번호를 못 읽음 | [x] |
| 댓글 요약 | 댓글이 있는 글로 "7번 글 댓글만 요약해줘" 입력 후 "비교" | 근거 목록에 7번 글 하나, RAG 칸 답변은 댓글 내용만 다룸 | 댓글 요약에 본문이 섞임 | [x] |
| 없는 게시글 번호 | "999번 게시글 요약해줘" 입력 후 "비교" | RAG 두 칸에 "999번 게시글이 없습니다"(다시 시도 버튼 없음), 단독 두 칸은 답변 | 없는 글을 다른 글로 대신함 | [x] |
| 무관한 요청 (`clarify`) | "오늘 날씨 알려줘" 입력 후 "비교" | AI 도우미와 같은 다시 묻는 안내만 보이고 칸은 그리지 않음 | 무관한 요청에 칸 4개 호출 | [x] |
| 결과 없음 | 게시판과 관련된 학습 질문이지만 게시판에 없는 주제(예: "레드-블랙 트리 삭제 연산은?") 입력 후 "비교" | "검색된 게시판 근거가 없습니다" 안내와 네 칸 답변 | 근거 0건에서 빈 화면·오류 | [x] |
| 빈 질문·길이 초과 | 빈칸(공백만)으로 "비교", 1001자 이상 붙여 넣고 "비교" | 입력 오류 안내, 칸을 그리지 않음 | 잘못된 입력이 모델 호출로 이어짐 | [x] (검증 봇 확인) |
| 한 모델 설정 누락 | `.env`에서 `GEMINI_API_KEY`를 비우고 서버 재시작 후 비교 | Gemini 두 칸에 "모델 설정 필요"와 "다시 시도", GPT 두 칸은 정상 | 설정 누락이 전체 실패로 번짐 | [x] (검증 봇 확인) |
| 다시 시도 | 위 상태에서 `GEMINI_API_KEY`를 되돌리고 서버 재시작 후 실패 칸의 "다시 시도" 클릭 | 그 칸만 답변으로 바뀌고 실제 모델명이 보이며, 다른 칸·근거 목록은 그대로 | 재시도가 전체를 다시 그리거나 다른 근거 사용 | [x] (검증 봇 확인) |
| 다시 시도 중 근거 글 수정 | 칸 하나가 실패한 상태에서 다른 탭으로 근거 글을 수정한 뒤 "다시 시도" | "게시글이 변경되었습니다. 다시 비교해 주세요" | 바뀐 글로 답 생성 | [x] (검증 봇 확인) |
| 도구 선택 실패 | `.env`의 `OPENAI_API_KEY`를 잘못된 값으로 바꾸고 서버 재시작 후 비교 | "요청 종류를 정하지 못했습니다. 다시 비교해 주세요" 안내, 칸을 그리지 않음, 다시 비교 가능 | 도구 선택 실패 후 의미 검색으로 대신하거나 화면이 멈춤 | [x] (검증 봇 확인) |
| 근거 수집 실패 | `.env`의 `OPENAI_EMBEDDING_MODEL`을 없는 모델명으로 바꾸고 서버 재시작 후 학습 질문으로 비교 | "근거를 모으지 못했습니다" 안내, 칸을 그리지 않음, 다시 비교 가능 | 근거 없이 RAG 칸을 호출 | [x] (검증 봇 확인) |
| 실행 기록 | 비교 후 게시판 상단의 실행 로그(`/logs`)를 열고 맨 위 실행을 클릭 | 모드 `compare`, 선택된 요청 종류, 사용한 도구(예: `get_post`)가 보임 | 비교 실행이 로그에 남지 않음 | [x] |
| 결과 미저장 | 비교 후 새로고침 | 이전 비교 결과가 남지 않음 | 결과 저장·복원 오동작 | [x] |
| 게시판에 없는 주제 (근거 부족·빈 답) | "A* 알고리즘 설명해줘" 입력 후 "비교" | 네 칸 모두 본문이 비어 있지 않음, RAG 칸은 답 또는 "게시판 글과 댓글에서 질문에 답할 충분한 근거를 찾지 못했습니다" 안내와 "근거 부족" 표시, "다시 시도" 버튼 없음 | A* 질문에서 Gemini+RAG 칸이 빈 채로 보인 버그 재발 | [x] |
