# 기능 구현 명세서

## 1. 기능과 목적

- **intent:** [docs/intent/summary-list.md](../intent/summary-list.md) (무엇을, 왜, 어디까지는 이 문서에서 읽는다)

## 2. 입력과 결과

- **실행 조건:** AI 도우미 채팅 또는 RAG 비교 화면에서 글 번호나 링크 없이 주제로 요약을 요청한다(예: "TCP에 대한 내용 요약해줘"). 번호·링크가 있는 요약 요청("7번 글 요약해줘")은 지금처럼 바로 글 요약(`summarize_thread`)으로 간다.
- **입력:**
  - 사용자 메시지(요약 요청 문장)
  - 앱이 전달하는 값: 검색으로 고른 가장 관련 높은 글 하나의 `post_id`
- **결과:**
  - 처리 순서: 의미 검색(`semantic_search`)으로 가장 관련 높은 글 하나를 고른 뒤, 그 글을 기존 글 요약(`summarize_thread`)으로 요약한다.
  - 채팅 답: 요약한 글 제목(출처 링크)과 핵심 3~5개를 항목마다 한 줄로 쓴 목록.
  - 단계 목록: `semantic_search` → `summarize_thread` · 글 <번호> 가 순서대로 보이고 각각 성공·실패가 표시된다.
  - 번호·링크로 요청한 요약도 같은 목록 모양으로 나온다.
  - 관련 글을 찾지 못하면(검색 결과 없음 또는 맨 위 점수가 하한 미만) 요약하지 않고 출처를 비운 채 주제 요약 전용 안내 "관련된 게시글을 찾지 못했습니다."를 보인다. 요약이 아닌 질문의 근거 부족 안내는 기존 문구 그대로다.
  - 번호 없이 "그 글 요약해줘"처럼 대상 글을 가리키기만 하면 지금처럼 글 번호를 되묻는다.
  - RAG 비교: 주제 요약 요청이면 한 번 검색해 고른 같은 글 하나를 GPT+RAG·Gemini+RAG 두 칸이 각자 핵심 3~5개 한 줄 목록으로 요약하고, 근거 목록에는 그 글 하나가 보인다. 관련 글이 없으면 두 RAG 칸에 위 전용 안내를 보인다. GPT 단독·Gemini 단독 두 칸은 지금처럼 답한다.
  - 요약이 아닌 질문의 처리와 답은 바뀌지 않는다. RAG 비교의 단독 두 칸은 바뀌지 않는다.
  - 저장하는 데이터는 기존 실행 기록(도구 호출 순서 포함) 외에 없다.
  - 별도 브랜치·별도 PR로 진행한다(게시판 디자인 PR #2와 분리).

## 3. 동작 흐름

1. **요청:**
   - AI 도우미: "TCP에 대한 내용 요약해줘"처럼 글 번호 없이 주제로 요약을 요청한다(`POST /api/agent/run {mode: 'chat', message}`).
   - RAG 비교: 같은 문장을 비교 화면에 넣는다(`POST /api/rag/compare {question}`).
2. **처리:**
   1. 도구 고르기: `chat_agent.select_tool`이 도구 하나를 고른다(`parallel_tool_calls=False` 그대로). 선택지에 `summarize_topic`(인자 없음)을 더한다. 설명은 "글 번호·링크 없이 주제(개념·키워드)를 밝혀 요약·정리를 요청할 때"다. 시스템 프롬프트는 이렇게 고친다.
      - 주제를 밝힌 요약 요청은 `summarize_topic`이다.
      - "그 글 요약해줘"처럼 주제도 번호도 없는 요약 요청은 지금처럼 `clarify(post)`다.
      - 번호·링크가 있으면 `summarize_thread`다.
   2. 글 고르기(공통 함수 `pick_topic_post(hits)`, 채팅과 비교가 같이 씀): 기존 `collect_evidence`로 `semantic_search`(`rag.retrieve(message)`)를 한 번 한다. hit가 있고 맨 위 hit의 `score`가 `TOPIC_MIN_SCORE`(0.3) 이상이면 그 `post_id` 하나를 고른다. hit가 0개이거나 점수가 하한 미만이면 "관련 글 없음"이다.
   3. AI 도우미(`run_chat.execute`):
      - 글을 골랐으면 그 글에 기존 MCP `summarize_thread {post_id, scope: 'full'}`을 부른다.
      - 관련 글이 없으면 `summarize_thread`를 부르지 않는다. `sources`는 비우고 `answer`는 `rag.NO_RELATED_POST`("관련된 게시글을 찾지 못했습니다.")로 끝낸다.
      - 두 호출 모두 기존 `attempt`로 기록한다.
   4. RAG 비교(`run_compare`):
      - 글을 골랐으면 기존 번호 요약 경로처럼 MCP `get_post`로 그 글 원문을 읽고, `rag.whole_post_evidence(post, comments, 'full')` 하나를 근거로 삼는다(근거 목록은 그 글 하나).
      - 관련 글이 없으면 `notice=NO_RELATED_POST`, `hits=[]`로 `rag.compare`를 부른다. 기존 `compare_cell`은 notice가 있으면 RAG 칸에서 모델을 부르지 않고 notice를 답으로 쓰므로, 두 RAG 칸에 전용 문구가 들어간다.
      - 단독 두 칸은 지금처럼 질문만으로 답한다.
   5. 요약 모양(목록):
      - AI 도우미: `board_mcp.summarize`가 본문 핵심을 `body_points`(문자열 배열, 1~5개, 각 1줄, 프롬프트는 3~5개 요청)로 받는다. 서버가 `"- 항목"` 줄로 이어 기존 `body_summary` 문자열에 넣는다. 번호 요약과 상세 [AI 요약]도 같은 모양이 된다.
      - RAG 비교: `rag.compare`가 `intent == 'summary'`이면 RAG 칸에 `summary=True`를 넘긴다. `compare_cell`은 이때 `GROUNDING_RULES`에 "근거 글의 핵심을 3~5개의 한 줄 항목 points로" 규칙을 덧붙이고, `SummaryAnswer {points: list[str] 1~5개, source_ids, insufficient_evidence}`로 받아 `"- 항목"` 줄로 이어 `answer`에 넣는다. 그래서 번호 요약 비교(intent `summary`)도 같은 목록 모양이 된다.
      - 다시 시도(`/api/rag/compare/cell`)도 같은 모양이어야 하므로, 요청에 `intent` 값을 받는다. `rag_compare.js`는 비교 응답의 `intent`를 그대로 보낸다.
3. **응답:**
   - AI 도우미: "본문 핵심" 아래 핵심 3~5줄 목록과 댓글 요약이 보이고, "참고 게시글"에 글 제목 링크가 보인다. 단계 목록은 `semantic_search` → `summarize_thread · 글 N`이다.
   - RAG 비교: 근거 목록에 그 글 하나, GPT+RAG·Gemini+RAG 칸에 각자 만든 3~5줄 목록이 보인다. 단독 두 칸은 지금과 같다. 실행 로그 intent는 둘 다 `summary`다.

| 상황 | 기능 동작 | 사용자에게 보이는 결과 |
| --- | --- | --- |
| 정상 처리(AI 도우미 주제 요약) | semantic_search → 맨 위 글 하나 → summarize_thread(full) | 글 제목 링크, 핵심 3~5줄 목록, 댓글 요약, 단계 2개 |
| 정상 처리(RAG 비교 주제 요약) | semantic_search 1회 → 같은 글 get_post → 4칸 병렬, RAG 두 칸은 같은 글을 목록으로 요약 | 근거 1건, RAG 두 칸 3~5줄 목록, 단독 두 칸은 지금과 같음 |
| 번호·링크 요약("7번 글 요약해줘") | 지금처럼 summarize_thread(채팅) / get_post(비교) | 같은 목록 모양 |
| 주제도 번호도 없는 요약("그 글 요약해줘") | 지금처럼 clarify(post) | 기존 "요약할 게시글" 안내 |
| 관련 글 없음(hit 0개 또는 맨 위 점수 < 0.3), AI 도우미 | summarize_thread를 부르지 않음, sources 비움 | "관련된 게시글을 찾지 못했습니다." 참고 게시글 없음. 단계는 `semantic_search · 성공` 하나 |
| 관련 글 없음, RAG 비교 | get_post를 부르지 않음, `notice=NO_RELATED_POST`, evidence 빈 목록 | 상단 상태 줄과 두 RAG 칸에 "관련된 게시글을 찾지 못했습니다.", 단독 두 칸은 정상 답 |
| 검색 실패(임베딩 오류 등) | 채팅: 기존 attempt 재시도 1회 뒤 중단. 비교: 기존대로 503 | 채팅: "요청을 완료하지 못했습니다." / 비교: "근거를 모으지 못했습니다. 다시 비교해 주세요" |
| 요약 실패(모델 오류, 항목 0개나 6개 이상, 빈 항목) | 채팅: summarize_thread가 `invalid_schema` 등 오류. 비교: 그 칸만 `failed` | 채팅: 기존 실패 안내 / 비교: 그 칸에 오류와 [다시 시도] |
| 요약이 아닌 질문 | 기존 경로 그대로. `INSUFFICIENT_ANSWER`와 `GROUNDING_RULES` 본문은 그대로 | 지금과 같은 답 |

### 3-1. 변경 범위

- **영향받는 사용자와 화면:** AI 도우미 채팅에서 요약을 부탁하는 사용자, 게시글 상세의 [AI 요약](같은 요약 함수라 목록 모양으로 바뀜), RAG 비교의 요약 요청(주제·번호 모두. RAG 두 칸만 바뀜), 실행 로그(intent `summary`, 도구 기록).
- **수정·추가 파일:**
  - `chat_agent.py`:
    - `summarize_topic` 선택지 클래스, `CHOICES`, `INTENTS['summarize_topic']='summary'`.
    - 시스템 프롬프트 문장 수정(주제 요약은 summarize_topic, 주제 없는 요약은 clarify(post)).
    - `TOPIC_MIN_SCORE = 0.3`, `pick_topic_post(hits)`.
    - `run_chat.execute`의 `summarize_topic` 분기, `run_compare`의 `summarize_topic` 분기.
  - `rag.py`:
    - `NO_RELATED_POST = '관련된 게시글을 찾지 못했습니다.'`.
    - `SummaryAnswer` 모델, 요약 규칙 문자열.
    - `compare`가 `intent == 'summary'`일 때 RAG 칸에 `summary=True` 전달. `compare_cell(..., summary=False)`의 요약 분기.
  - `board_mcp.py`: `ThreadSummary.body_summary` → `body_points: list[str] | None`(1~5개), 프롬프트 수정, `summarize`가 `- ` 줄로 이어 `body_summary`로 반환(MCP 응답 키는 그대로).
  - `app.py`: `/api/rag/compare/cell`이 선택 입력 `intent`를 받아 `'summary'`이면 `compare_cell(..., summary=True)`. 그 밖의 값이나 생략이면 지금 동작.
  - `static/rag_compare.js`: 다시 시도 요청 본문에 비교 응답의 `intent`를 더한다(한 줄).
  - `static/board.js`, 템플릿: 수정하지 않는다.
- **API·데이터 변경:**
  - `/api/rag/compare/cell` 요청에 선택 필드 `intent`가 생긴다. 없으면 지금과 같다.
  - 그 밖의 응답 키는 그대로이고, `answer`·`body_summary` 값이 여러 줄 목록이 될 뿐이다.
  - DB 스키마 변경은 없다.
- **선택한 방식과 이유:**
  - 주제 요약을 알아보는 방법: 모델이 고르는 선택지 `summarize_topic`을 하나 더하고, 실행은 기존 도구를 이어 부른다.
    - 버린 대안: "요약·정리" 정규식으로 알아보기("핵심만 알려줘"를 놓침).
    - 버린 대안: `parallel_tool_calls`(요약할 글 번호가 검색 뒤에야 정해짐).
  - 글 고르기는 함수 하나(`pick_topic_post`)로 채팅과 비교가 같이 쓴다. 두 화면이 같은 글을 고르고 같은 하한을 쓰게 하기 위해서다.
  - 비교의 "관련 글 없음"은 기존 `notice` 경로(없는 번호 글과 같은 방식)를 그대로 쓴다. 그래서 RAG 칸에서 모델을 부르지 않고, 단독 칸은 그대로다.
  - 비교 RAG 칸은 MCP `summarize_thread`가 아니라 `get_post` 원문 + 각 모델 요약으로 한다. 두 모델이 각자 요약해야 비교가 되고, 기존 비교의 번호 요약 방식과 같기 때문이다.
  - 목록 모양은 배열로 받아 서버가 잇는다. "1~5개 한 줄"을 코드로 검사할 수 있고 화면 JS를 바꾸지 않아도 된다.
  - 하한은 `rag.retrieve`가 아니라 주제 요약 분기에만 둔다. 요약이 아닌 질문은 지금과 같아야 하기 때문이다.
  - 전용 문구 `NO_RELATED_POST`는 주제 요약에만 쓴다. 기존 `INSUFFICIENT_ANSWER`는 일반 질문용으로 그대로 둔다.
- **위험 항목:**
  1. `TOPIC_MIN_SCORE` 0.3은 임시값이다. 구현 때 실제 게시판 글로 관련 주제("TCP")와 무관한 주제("날씨")의 점수를 재서 조정한다.
  2. 아주 짧은 글은 항목이 1~2개일 수 있다(검사는 1~5개 허용, 프롬프트는 3~5개 요청).
  3. 댓글 요약(`comments_summary`)은 문단 그대로다.
  4. 번호 요약 비교(intent `summary`)도 RAG 칸이 목록 모양으로 바뀐다. intent의 "번호 요약도 같은 모양"에 맞춘 것이다.
  5. `static/rag_compare.js`는 PR #2(게시판 디자인)도 고치는 파일이다. 두 PR을 합칠 때 다시 시도 요청 줄에서 충돌할 수 있다. 바꾸는 곳은 요청 본문 한 줄로 최소화했다.
  6. 기존 4절 테스트 중 `INSUFFICIENT_ANSWER`를 기대하는 주제 요약 테스트와 `test_rag_compare_topic_request_uses_search_evidence`(MCP 호출 0회, 네 칸 일반 답 기대)는 새 동작과 어긋난다. 검증 봇이 고쳐야 한다.

## 4. 완료 기준과 검증

자동화 테스트의 파일이나 함수와 기대 동작을 기록한다. 실제 호출과 모의 응답을 구분한다.

| 테스트 상황 | 확인 방법 | 테스트 위치 (파일::함수) | 실제/모의 | 기대 결과 | 검증 이유 |
| --- | --- | --- | --- | --- | --- |
| `summarize_topic` 선택지 정의 | `CHOICE_BY_NAME`, `CHOICES`, 스키마, `INTENTS`를 직접 검사 | tests/test_summary_list.py::test_summarize_topic_choice_has_no_arguments_and_summary_intent | 모의 없음(코드 검사) | 선택지가 있고 인자가 없으며 인자를 주면 거부, intent는 `summary` | 선택지 누락, 인자를 받는 스키마, intent 누락 |
| 관련도 하한 값 | `chat_agent.TOPIC_MIN_SCORE` 값 확인 | tests/test_summary_list.py::test_topic_min_score_is_spec_value | 모의 없음(코드 검사) | `0.3` | 명세와 다른 하한(값을 바꾸면 명세 3-1절과 이 테스트를 함께 고친다) |
| `pick_topic_post` 경계: 정확히 하한, 하한 + 0.4, 하한 − 1e-9, hit 0개 | `chat_agent.pick_topic_post(hits)`를 직접 부름(점수 내림차순 hit, 맨 위 글 23) | tests/test_summary_list.py::test_pick_topic_post_boundaries[exactly-limit, above-limit, just-below-limit, no-hits] | 모의 없음(단위) | 하한 이상이면 글 23(post_id 문자열이나 hit 사전 모두 허용), 미만이나 0개면 고르지 않음(거짓 값) | `>`와 `>=` 혼동, 빈 목록 예외 |
| 채팅과 비교가 `pick_topic_post`를 함께 씀 | `pick_topic_post`를 항상 None을 내는 함수로 바꾸고 점수 0.9 hit로 요청 | tests/test_summary_list.py::test_chat_topic_summary_uses_pick_topic_post, ::test_rag_compare_topic_uses_pick_topic_post | 모의(검색·MCP·모델), 비교는 임시 MongoDB | 두 경로 모두 검색 hit를 넘겨 한 번 부르고, 결과를 따라 "관련된 게시글을 찾지 못했습니다."로 끝냄(MCP 호출 0회) | 채팅과 비교가 하한을 따로 구현해 다른 글을 고르는 오류 |
| 번호 없는 주제 요약 요청 "TCP에 대한 내용 요약해줘" | 실제 `select_tool`에 가짜 LangChain 모델(`summarize_topic` 반환), 가짜 검색(맨 위 글 23, 0.82), 가짜 MCP로 `/api/agent/run` 호출 | tests/test_summary_list.py::test_unnumbered_topic_request_routes_to_summarize_topic | 모의(모델·검색·MCP) | 바인딩한 도구에 `summarize_topic`, `parallel_tool_calls=False`, 시스템 프롬프트에 `summarize_topic`·`주제`·`clarify(post)`, `retrieve(message)` 1회, MCP `summarize_thread {post_id:'23', scope:'full'}`, intent `summary` | 주제 요약이 일반 답변 경로로 새는 원래 버그, 프롬프트 문장 미변경 |
| 주제도 번호도 없는 "그 글 요약해줘" | 실제 `select_tool`에 가짜 모델(`clarify(post)` 반환), 검색은 부르면 실패 | tests/test_summary_list.py::test_bare_summary_request_clarifies_post | 모의(모델·검색·MCP) | 시스템 프롬프트에 `summarize_topic`과 `clarify(post)` 규칙이 함께 있음, `status: clarify`, 답은 `POST_PROMPT`, 도구 호출 0회 | 주제 없는 요약을 검색·요약으로 보내 아무 글이나 요약하는 오류(모델이 실제로 고르는지는 live 행에서 확인) |
| 맨 위 점수 = 하한(정확히 0.3), 하한 + 0.25 | `select_tool`을 `summarize_topic`으로 고정, 가짜 검색 점수 조절 | tests/test_summary_list.py::test_topic_summary_at_or_above_limit_summarizes_top_post[exactly-limit, above-limit] | 모의(검색·MCP) | `summarize_thread(23, full)` 1회, 출처는 글 23 하나(hit 24·25 제외), 단계 `semantic_search` → `summarize_thread`·글 23, 실행 기록 mode `chat`·intent `summary`·도구 2개 | `>`와 `>=` 혼동, 맨 위가 아닌 글 요약, 출처에 검색 hit 전부를 넣는 실수, 단계·기록 누락 |
| 맨 위 점수 = 하한 − 1e-9, 하한 − 0.2, hit 0개 | 위와 같음 | tests/test_summary_list.py::test_topic_summary_below_limit_or_without_hits_says_no_related_post[just-below-limit, far-below-limit, no-hits] | 모의(검색·MCP) | `rag.NO_RELATED_POST`, MCP 호출 0회, `summary` 없음, 출처 없음, 단계 `semantic_search · 성공` 하나, intent `summary` | 먼 글을 요약해 지어내는 오류, 일반 근거 부족 문구를 잘못 씀, 빈 hit에서의 예외 |
| 주제 요약 전용 문구와 일반 문구 | 두 상수를 직접 비교 | tests/test_summary_list.py::test_no_related_post_text_is_separate_from_insufficient_answer | 모의 없음(코드 검사) | `NO_RELATED_POST == '관련된 게시글을 찾지 못했습니다.'`, `INSUFFICIENT_ANSWER`는 기존 문구 그대로 | 일반 질문 문구까지 바꾸는 범위 초과 |
| 검색 실패(임베딩 오류) | 가짜 `retrieve`가 `model_transient`를 계속 냄 | tests/test_summary_list.py::test_topic_search_failure_skips_summary | 모의(검색·MCP) | 재시도 1회 뒤 중단, MCP 호출 0회, `partial`, "요청을 완료하지 못했습니다." | 실패한 검색 뒤 요약을 부르는 오류, 재시도 누락 |
| 요약 실패(`summarize_thread`가 `{error: invalid_schema}`) | 가짜 MCP가 오류를 돌려줌 | tests/test_summary_list.py::test_topic_summary_failure_shows_failed_step_without_sources | 모의(검색·MCP) | 단계 `semantic_search · 성공` → `summarize_thread · 글 23 · 실패`, 실패 목록에 `invalid_schema`, 출처 없음, `partial` | 실패를 숨기거나 검색 결과를 출처로 보이는 오류 |
| `body_points` 1·3·5개 | `board_mcp.summarize`에 가짜 `generate_json`(실제 `llm._parse_json` 스키마 검사 사용) | tests/test_summary_list.py::test_body_points_are_joined_as_dash_lines[1, 3, 5] | 모의(모델) | `body_summary`가 `- 항목` 줄을 `\n`으로 이은 문자열, 응답 키는 `body_summary`·`comments_summary`만, 프롬프트에 `body_points`·`3~5` | 잇기 형식 오류, 응답 키 변경, 프롬프트 누락 |
| `body_points` 0개, 6개, 빈 문자열, 공백 항목, 여러 줄 항목, 없음(null) | 같은 방식. 이웃한 올바른 값(1개·5개)이 먼저 통과하는지도 확인 | tests/test_summary_list.py::test_body_points_out_of_range_are_invalid_schema[zero-points, six-points, empty-point, blank-point, multi-line-point, missing-points] | 모의(모델) | 올바른 값은 통과, 잘못된 값은 `ModelError('invalid_schema')` | 항목 수·빈 항목 검증 누락, 경계 1·5에서의 잘못된 거부 |
| 댓글만 요약(scope `comments`) | 같은 방식, `body_points: null`과 문단 `comments_summary` | tests/test_summary_list.py::test_comment_summary_stays_a_paragraph | 모의(모델) | `body_summary` null, `comments_summary`는 받은 문단 그대로(`- ` 없음) | 댓글 요약까지 목록으로 바꾸는 범위 초과 |
| 상세 [AI 요약], "7번 글 요약해줘", 주제 요약의 같은 모양 | 실제 MCP stdio 서버(가짜 게시판·가짜 모델)로 세 경로 호출 | tests/test_summary_list.py::test_numbered_detail_and_topic_summaries_share_list_shape | 실제 stdio + 모의(모델·게시판·검색) | 세 응답 모두 `summary` 키가 `body_summary, comments_summary, scope, comment_count, source` 그대로, `body_summary`는 같은 3줄 목록, 댓글 요약은 문단, 번호 요약 단계 1개·주제 요약 단계 2개 | 경로마다 다른 모양, MCP 응답 키 변경, 번호 요약 경로 변경 |
| 요약이 아닌 학습 질문(맨 위 점수 0.05) | `select_tool`을 `semantic_search`로 고정, 낮은 점수 hit | tests/test_summary_list.py::test_general_question_ignores_topic_limit | 모의(검색·답변 모델·MCP) | 하한을 적용하지 않고 모델 답과 출처를 그대로 냄, intent `question`, MCP 호출 0회 | 하한을 `rag.retrieve`나 일반 질문에 넣는 범위 초과 |
| 요약이 아닌 학습 질문, hit 0개 | `select_tool`을 `semantic_search`로 고정, 빈 검색 | tests/test_summary_list.py::test_general_question_without_hits_keeps_insufficient_answer | 모의(검색·MCP) | 답은 `INSUFFICIENT_ANSWER`(전용 문구 아님), 출처 없음, intent `question` | 일반 질문에 주제 요약 전용 문구가 새는 오류 |
| `GROUNDING_RULES` 문자열 | 현재 문자열과 정확히 비교 | tests/test_summary_list.py::test_grounding_rules_unchanged | 모의 없음(코드 검사) | 같음 | 일반 답변 규칙 변경(요약 규칙은 덧붙이기만 함) |
| RAG 비교 주제 요약(관련 글 있음) | 실제 `select_tool`에 가짜 모델(`summarize_topic`), 임시 DB에 표식 글 하나, 가짜 공급자(시스템 지시에 `points`가 있으면 points 배열로 답함)로 `/api/rag/compare` | tests/test_summary_list.py::test_rag_compare_topic_request_uses_search_evidence | 모의(모델·임베딩·공급자), 실제 MCP stdio·임시 MongoDB | 200, intent `summary`, 검색 1회, MCP `get_post` 1회(그 글), 근거는 그 글 하나(`chunk_no: null`, `scope: full`), RAG 두 칸은 각자 `- ` 3줄 목록과 그 글 출처, 단독 두 칸은 기존 답·지시에 `points` 없음, 실행 로그 intent `summary`·`ok` | 비교에서 주제 요약이 일반 검색 답으로 새거나 여러 글을 근거로 쓰는 오류, 단독 칸 변경 |
| RAG 비교 주제 요약(관련 글 없음: hit 0개, 맨 위 점수 하한 − 0.01) | 같은 방식, 빈 DB 또는 낮은 점수 hit | tests/test_summary_list.py::test_rag_compare_topic_without_related_post_uses_notice[no-hits, below-limit] | 모의, 임시 MongoDB | `notice`와 두 RAG 칸 답이 `NO_RELATED_POST`, 근거 빈 목록, `get_post` 0회, 모델 호출은 단독 두 칸만, 단독 칸은 기존 답 | 관련 없는 글을 비교 근거로 쓰는 오류, RAG 칸에서 모델을 헛되이 부르는 오류 |
| RAG 비교 요약 칸 points 0개, 6개, 빈 항목, 공백 항목 | GPT+RAG에만 잘못된 points, Gemini+RAG에는 바로 옆의 올바른 값(1개·5개) | tests/test_summary_list.py::test_rag_compare_invalid_points_fail_only_that_cell[zero-points, six-points, empty-point, blank-point] | 모의(공급자), 임시 MongoDB | GPT+RAG만 `failed`·`invalid_schema`, Gemini+RAG는 목록, 단독 칸은 기존 답 | 항목 수·빈 항목 검증 누락, 한 칸 실패가 다른 칸을 깨는 오류 |
| 번호 요약 비교 "7번 게시글 요약해줘" | 기존 테스트에 칸 답 확인 한 줄 추가 | tests/test_rag_compare.py::test_numbered_post_uses_only_that_post[×2] | 모의, 실제 MCP stdio·임시 MongoDB | 기존 확인에 더해 RAG 두 칸 답은 `- ` 목록, 단독 두 칸은 `{model} answer` | 번호 요약 비교가 목록 모양이 되지 않는 오류 |
| 다시 시도 `/api/rag/compare/cell`의 `intent` | `intent`가 `summary`, 생략, `question`, `7`인 RAG 칸과 `summary`인 단독 칸 | tests/test_summary_list.py::test_retry_cell_intent_summary_returns_list[rag-summary, rag-omitted, rag-other-value, rag-non-string, standalone-summary] | 모의(공급자), 임시 MongoDB | `summary` RAG 칸만 `- ` 목록, 나머지는 기존 답, 모두 200, 모델 호출 1회 | 다시 시도가 원래 칸과 다른 모양을 내는 오류, 잘못된 intent 값에서 400·500 |
| 비교 화면 다시 시도 요청에 `intent` | Playwright(Chrome)로 비교 화면을 열고 intent `summary` 응답의 실패 칸 [다시 시도] 클릭 | tests/test_summary_list.py::test_compare_page_retry_sends_intent | 모의(API 응답), 실제 브라우저 | 요청 본문이 `{question, model, rag, intent: 'summary', evidence(제목 제외)}`, 다시 받은 목록이 보임 | `rag_compare.js`가 intent를 빠뜨려 다시 시도가 문단으로 돌아가는 오류 |
| 기존 경로 그대로: 번호·링크 요약, 댓글 번호 요청, 일반 질문, 검색·글쓰기·중복, 실행 기록 | 기존 테스트 그대로 실행 | tests/test_chat.py::test_summary_validates_selected_id_against_current_message, ::test_numbered_korean_comment_request_routes_to_mcp, ::test_langchain_routes_standalone_learning_question, ::test_chat_tools_and_run_record_are_unchanged, ::test_actual_stdio_summary_scopes_and_search | 모의(기존 방식) | 모두 통과 | 번호 요약·일반 질문 경로 회귀 |
| RAG 비교 나머지 | 기존 테스트 실행. 가짜 공급자는 시스템 지시에 `points`가 있을 때만 points로 답하도록 바꿈 | tests/test_rag_compare.py (전체) | 모의, 임시 MongoDB | 모두 통과(실행 로그 `ok` 포함) | 비교 화면 회귀 |
| 고치지 않을 파일 | `git diff --exit-code origin/how-to-song...HEAD -- static/board.js templates` | 명령(pytest 아님) | 실제(저장소) | 변경 없음(종료 코드 0) | 게시판 화면 JS·템플릿 변경(이번 범위 아님) |
| 실제 모델 주제 요약 모양 | `BOARD_TEST_OPENAI=1`과 `OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`이 있을 때만. 4문단 TCP 본문으로 `board_mcp.summarize(full)` | tests/test_summary_list.py::test_live_topic_summary_is_short_dash_list | 실제(OpenAI). 없으면 건너뜀 | `body_summary`가 3~5줄이고 모든 줄이 `- 내용`, 댓글 요약은 목록이 아님 | 모델이 3~5개 요청을 지키지 않거나 줄 형식이 어긋나는 오류 |
| 실제 모델 도구 선택 | 같은 조건. `select_tool`에 세 문장 | tests/test_summary_list.py::test_live_topic_and_bare_summary_routing | 실제(OpenAI). 없으면 건너뜀 | "TCP에 대한 내용 요약해줘" → `summarize_topic`, "그 글 요약해줘" → `clarify(post)`, "7번 글 요약해줘" → `summarize_thread(7, full)` | 프롬프트 문장이 실제 모델에서 의도대로 고르지 못하는 오류 |
| 전체 자동 테스트 | `BOARD_TEST_MONGODB_URI`에 임시 mongod를 주고 `.venv/Scripts/python.exe -m pytest -q` | tests/ 전체 | 모의 + 임시 MongoDB(브라우저·live는 조건 없으면 건너뜀) | 실패 0. MCP stdio 테스트가 `mcp_disconnected`로 실패하면 단독으로 다시 돌려 부하 탓인지 구분 | 다른 기능 회귀 |

결과(1회차, 2026-12-16): 승인본 3개 파일 SHA256 일치, test_chat.py는 승인된 두 줄만 변경, `git diff --check` 종료 코드 0, `static/board.js`·`templates` 변경 없음. 4절 세 파일 반복 실행 4회 중 3회 실패 0, 1회 부하성 실패 1개(단독 재실행 통과). 실제 임베딩 관련도 0.3 실측과 live 모델 테스트는 하지 않았다.

결과(2회차, 2026-12-16, PR #3 73e7219 merge): 주제 요약 승인본(test_summary_list.py, 명세는 1회차 기록 외 동일) SHA256 일치, test_board_design.py는 52b8b61과 동일, test_rag_compare.py는 PR #2 빈 카드 검사와 PR #3 points 검사를 모두 담음, test_chat.py는 승인된 두 줄만 변경. 두 부모 대비 테스트 삭제·약화·skip 추가 없음. `static/rag_compare.js`는 52b8b61 대비 다시 시도에 `intent`를 넘기는 4줄만 바뀌어 고정 카드·찾는 중·빈 카드 복원·오래된 응답 무시가 유지됨. 4개 테스트 파일 3회 모두 221개 통과·2개 건너뜀, 전체 pytest 346개 통과·8개 건너뜀(브라우저·live 조건부), `git diff --check 52b8b61 73e7219` 종료 코드 0. 실제 임베딩 관련도 0.3 실측과 live 모델 테스트는 하지 않았다.

### 4-1. 최종 검증 기록

검증 봇이 최종 검증마다 한 줄씩 추가한다. 실패 횟수는 이 표로 센다.

| 회차 | 날짜 | PR·커밋 | 판정 (머지 가능/수정 필요) | 이유 |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-16 | PR #3 46ce6c4 | 머지 가능 | 4절 세 파일 4회 실행 중 3회 197개 통과·2개 건너뜀, 1회만 기존 테스트 test_search_posts_evidence_is_up_to_ten_posts가 503으로 실패했고 단독 재실행에서 통과(부하성). 약해지거나 지워진 테스트 없음. 전체 pytest는 사용자 요청으로 생략 |
| 2 | 2026-12-16 | PR #3 73e7219 | 머지 가능 | 두 승인본 일치·테스트 삭제/약화 없음, rag_compare.js 충돌 해결이 PR #2 동작 보존, 4개 파일 3회 221개 통과·전체 346개 통과·8개 건너뜀, 실패 0 |

## 5. 유저 테스트 검증

사용자가 브라우저에서 따라 할 절차를 기록한다. 직접 확인한 결과에만 확인 완료를 표시한다.

| 테스트 상황 | 확인 방법 | 기대 결과 | 검증 이유 | 확인 완료 |
| --- | --- | --- | --- | --- |
| 주제 요약 | AI 도우미에 "TCP에 대한 내용 요약해줘"를 보낸다 | "본문 핵심" 아래 `- ` 로 시작하는 짧은 목록 3~5줄과 댓글 요약 문단, "참고 게시글"에 글 23 "TCP 연결 수립에서 SYN과 ACK" 하나, 단계 `semantic_search · 성공` → `summarize_thread · 글 23 · 성공` | 실제 임베딩 점수에서 하한 0.3이 관련 글을 통과시키는지, 실제 모델이 3~5줄을 지키는지, 화면이 줄바꿈 목록으로 보이는지(자동 테스트는 모의·live 조건부) | [ ] |
| 관련 없는 주제 요약 | "오늘 날씨에 대한 내용 요약해줘"처럼 게시판에 없는 주제로 요약을 요청한다 | "관련된 게시글을 찾지 못했습니다.", 참고 게시글 없음, 요약 없음, 단계 `semantic_search · 성공` 하나(도구 선택이 clarify면 기존 안내) | 하한 0.3이 먼 글을 걸러 내는지(실측 위험 항목 1), 전용 문구가 보이는지 | [ ] |
| 주제 없는 요약 | "그 글 요약해줘"를 보낸다 | "요약할 게시글 링크나 ID를 보내 주세요."로 되묻고 단계 없음 | 실제 모델이 주제 없는 요약을 summarize_topic으로 보내지 않는지 | [ ] |
| 번호 요약 | "7번 글 요약해줘"를 보낸다 | 본문 핵심이 `- ` 목록, 단계 `summarize_thread · 글 7 · 성공` 하나, 참고 게시글 글 7 | 번호 요약도 같은 모양인지, 번호 경로가 바뀌지 않았는지 | [ ] |
| 상세 [AI 요약] | 아무 글 상세에서 [AI 요약] 버튼을 누른다 | 본문 요약이 `- ` 목록 줄로 보이고 댓글 요약은 문단 | 같은 함수를 쓰는 상세 화면의 모양과 표시 | [ ] |
| 일반 질문 | "BFS에서 방문 표시는 언제 해?"처럼 요약이 아닌 학습 질문을 보낸다 | 지금과 같은 문단 답과 참고 게시글, 단계 `semantic_search · 성공` 하나 | 요약이 아닌 질문이 바뀌지 않았는지 | [ ] |
| 댓글 요약 | "7번 글 댓글 요약해줘"를 보낸다 | 댓글 요약이 목록이 아닌 문단으로 보임(댓글이 없으면 "아직 댓글이 없다.") | 댓글 요약은 범위 밖이라 문단 그대로인지 | [ ] |
| RAG 비교 주제 요약 | RAG 비교 화면에 "TCP에 대한 내용 요약해줘"를 넣고 [비교]를 누른다 | 근거 목록에 글 23 하나, GPT+RAG·Gemini+RAG 칸에 각자 `- ` 목록 3~5줄, GPT 단독·Gemini 단독 칸은 지금 같은 문단 답 | 두 RAG 칸이 같은 글을 목록으로 요약하는지, 단독 칸이 그대로인지 | [ ] |
| RAG 비교 관련 없는 주제 | RAG 비교 화면에 "오늘 날씨에 대한 내용 요약해줘"를 넣는다 | 상단과 두 RAG 칸에 "관련된 게시글을 찾지 못했습니다.", 근거 목록 없음, 단독 두 칸은 정상 답 | 비교 화면의 관련 글 없음 안내 | [ ] |
| RAG 비교 다시 시도 | 주제 요약 비교에서 RAG 칸이 실패했을 때 [다시 시도]를 누른다(실패가 안 나면 개발자 도구 네트워크 탭에서 `/api/rag/compare/cell` 요청 본문의 `intent: "summary"`를 확인) | 다시 받은 칸도 `- ` 목록 | 다시 시도가 문단으로 돌아가지 않는지 | [ ] |
