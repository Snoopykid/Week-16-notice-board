# 기능 구현 명세서

## 1. 기능과 목적

- **intent:** [docs/intent/summary-list.md](../intent/summary-list.md) (무엇을, 왜, 어디까지는 이 문서에서 읽는다)

## 2. 입력과 결과

- **실행 조건:** AI 도우미 채팅에서 글 번호나 링크 없이 주제로 요약을 요청한다(예: "TCP에 대한 내용 요약해줘"). 번호·링크가 있는 요약 요청("7번 글 요약해줘")은 지금처럼 바로 글 요약(`summarize_thread`)으로 간다.
- **입력:**
  - 사용자 메시지(요약 요청 문장)
  - 앱이 전달하는 값: 검색으로 고른 가장 관련 높은 글 하나의 `post_id`
- **결과:**
  - 처리 순서: 의미 검색(`semantic_search`)으로 가장 관련 높은 글 하나를 고른 뒤, 그 글을 기존 글 요약(`summarize_thread`)으로 요약한다.
  - 채팅 답: 요약한 글 제목(출처 링크)과 핵심 3~5개를 항목마다 한 줄로 쓴 목록.
  - 단계 목록: `semantic_search` → `summarize_thread` · 글 <번호> 가 순서대로 보이고 각각 성공·실패가 표시된다.
  - 번호·링크로 요청한 요약도 같은 목록 모양으로 나온다.
  - 관련 글을 찾지 못하면 요약하지 않고 기존 근거 부족 안내("게시판 글과 댓글에서 질문에 답할 충분한 근거를 찾지 못했습니다")를 보인다.
  - 요약이 아닌 질문의 처리와 답은 바뀌지 않는다. RAG 비교 화면은 바뀌지 않는다.
  - 저장하는 데이터는 기존 실행 기록(도구 호출 순서 포함) 외에 없다.
  - 별도 브랜치·별도 PR로 진행한다(게시판 디자인 PR #2와 분리).

## 3. 동작 흐름

1. **요청:** AI 도우미에 "TCP에 대한 내용 요약해줘"처럼 글 번호 없이 주제로 요약을 요청한다. 화면은 지금처럼 `POST /api/agent/run {mode: 'chat', message}`를 보낸다.
2. **처리:**
   1. `chat_agent.select_tool`이 도구 하나를 고른다(지금처럼 `parallel_tool_calls=False`). 선택지에 `summarize_topic`(인자 없음)을 하나 더한다. 설명은 "글 번호·링크 없이 주제로 요약·정리를 요청할 때"다. 시스템 프롬프트의 "글 요약은 명시한 게시글 링크 또는 ID가 없으면 clarify(post)" 문장을 "번호·링크 없이 주제로 요약을 요청하면 summarize_topic"으로 바꾼다. 번호가 있으면 지금처럼 `summarize_thread`다.
   2. `summarize_topic`이 선택되면 `execute`가 두 단계를 차례로 부른다.
      - ① 기존 `collect_evidence`로 `semantic_search`(`rag.retrieve(message)`)를 한다. 맨 위 hit의 점수(`score`, 코사인 유사도)가 `TOPIC_MIN_SCORE` 이상이면 그 `post_id` 하나를 고르고, 미만이면 근거 부족으로 끝낸다.
      - ② 그 글에 기존 MCP `summarize_thread {post_id, scope: 'full'}`을 부른다.
      두 호출 모두 기존 `attempt`로 기록하므로 단계 목록과 실행 로그에 순서대로 남는다. 도구 예산(6회)과 60초 제한은 그대로다.
   3. 요약 모양: `board_mcp.summarize`가 모델에게 본문 핵심을 문단 대신 3~5개 항목 목록 `body_points`(문자열 배열)로 받는다. 서버가 이를 `"- 항목"` 줄로 이어 기존 `body_summary` 문자열에 넣는다. 그래서 응답 형식과 화면 JS(`renderSummary`, `.body`는 줄바꿈을 그대로 보임)는 바뀌지 않는다. 같은 함수를 쓰므로 번호 요약, 상세 화면 [AI 요약]도 같은 모양이 된다.
3. **응답:** 채팅 답에 "본문 핵심" 아래 핵심 3~5줄 목록과 "댓글 요약"이 보이고, "참고 게시글"에 요약한 글 제목 링크가 보인다(기존 `summary.source`). 단계 목록은 `semantic_search · 성공` → `summarize_thread · 글 N · 성공` 순서다. 실행 기록의 intent는 `summary`, mode는 `chat`이다.

| 상황 | 기능 동작 | 사용자에게 보이는 결과 |
| --- | --- | --- |
| 정상 처리(주제 요약) | semantic_search로 맨 위 글 하나 → summarize_thread(full) | 글 제목 링크, 핵심 3~5줄 목록, 댓글 요약, 단계 2개 |
| 번호·링크 요약("7번 글 요약해줘") | 지금처럼 summarize_thread만 호출 | 같은 3~5줄 목록 모양, 단계 1개 |
| 결과 없음(검색 hit 0개) | summarize_thread를 부르지 않음 | `INSUFFICIENT_ANSWER` "게시판 글과 댓글에서 질문에 답할 충분한 근거를 찾지 못했습니다." 단계는 semantic_search 하나 |
| 관련도가 낮은 글만 있음(맨 위 hit 점수 < `TOPIC_MIN_SCORE`) | summarize_thread를 부르지 않음 | `INSUFFICIENT_ANSWER` 안내. 단계는 `semantic_search · 성공` 하나 |
| 검색 실패(임베딩 오류 등) | 기존 attempt 재시도 1회 뒤 중단, summarize_thread 호출 안 함 | 기존 실패 안내 "요청을 완료하지 못했습니다." + 실패 목록 |
| 요약 실패(모델 오류, 항목 수 위반) | summarize_thread가 `{error}`를 돌려줌. 기존대로 실패 기록 | 기존 실패 안내, 단계에 `summarize_thread · 글 N · 실패`, 참고 게시글엔 검색 결과 없음 |
| 모델이 항목을 6개 이상 주거나 빈 항목 | 검증 실패 → `invalid_schema` | 요약 실패와 같음 |
| 요약이 아닌 질문 | semantic_search / search_posts 등 기존 경로 그대로. `GROUNDING_RULES`는 고치지 않음 | 지금과 같은 답 |
| 도구 선택이 clarify | 기존대로 | 기존 안내 |

### 3-1. 변경 범위

- **영향받는 사용자와 화면:** AI 도우미 채팅에서 요약을 부탁하는 사용자, 게시글 상세의 [AI 요약] 버튼(같은 요약 함수라 목록 모양으로 바뀜), 실행 로그(intent `summary`, 도구 2개가 기록됨). RAG 비교 화면은 바뀌지 않는다. 비교의 요약 셀은 `get_post` 원문을 쓰므로 영향이 없다.
- **수정·추가 파일:**
  - `chat_agent.py`: `summarize_topic` 선택지 클래스, `CHOICES`, `INTENTS['summarize_topic']='summary'`, 시스템 프롬프트 한 문장, `execute`의 `summarize_topic` 분기(기존 `collect_evidence`와 `summarize_thread` 분기를 이어 부름), 관련도 하한 상수 `TOPIC_MIN_SCORE = 0.3`(주제 요약에만 적용. 일반 질문 경로와 `rag.retrieve`는 그대로).
  - `board_mcp.py`: `ThreadSummary.body_summary`를 `body_points: list[str] | None`(각 항목 1줄, 1~5개)으로 바꾸고, 프롬프트에 "본문 핵심을 3~5개의 한 줄 항목으로"를 넣는다. `summarize`는 항목을 `- ` 줄로 이어 `body_summary` 문자열로 돌려준다(MCP 응답 키는 그대로).
  - `static/board.js`, 템플릿, `rag.py`, `app.py`: 수정하지 않는다.
- **API·데이터 변경:** 없음. `/api/agent/run` 응답 키와 MCP `summarize_thread` 응답 키는 그대로다. `body_summary` 값의 모양만 여러 줄 목록이 된다. DB 스키마도 그대로다(`agent_runs.intent`에 이미 있는 `summary` 값을 쓴다).
- **선택한 방식과 이유:**
  - 주제 요약을 알아보는 방법:
    - 버린 대안 A: semantic_search가 선택된 뒤 메시지에 "요약·정리"가 있는지 정규식으로 보기. "핵심만 알려줘" 같은 말을 놓친다.
    - 버린 대안 B: 요청당 도구를 여러 개 고르게 하기(`parallel_tool_calls=True`). 두 번째 도구에 넣을 post_id가 검색 뒤에야 정해져서 맞지 않는다.
    - 고른 방법: 모델이 고르는 선택지 `summarize_topic`을 하나 더하고, 실행은 기존 두 도구를 순서대로 이어 부른다. 새 MCP 도구나 새 API는 없다(intent 제약 "기존 기능을 이어 쓴다").
  - 목록 모양은 모델이 지키도록 맡기지 않고 배열로 받아 서버가 잇는다. 그래야 "3~5개 한 줄"을 코드로 검사할 수 있고, 화면 JS를 바꾸지 않아도 된다.
  - 하한은 `rag.retrieve`에 넣지 않고 주제 요약 분기에만 둔다. 일반 질문 경로는 모델의 `insufficient_evidence` 판단을 이미 쓰고 있고, "요약이 아닌 질문은 그대로" 조건을 지켜야 하기 때문이다.
  - 요약이 아닌 질문은 지금과 같아야 하므로 `rag.py`의 `GROUNDING_RULES`는 고치지 않는다(검증 봇이 찾은 원인은 요약을 일반 답변 경로로 보낸 데 있었다).
- **위험 항목:**
  1. 관련도 하한(주인님 결정, 2026-12-16): 주제 요약은 맨 위 글 점수가 `TOPIC_MIN_SCORE`보다 낮으면 근거 부족 안내를 보인다. 처음 값 0.3은 임시값이다. `text-embedding-3-small`의 한국어 점수 분포를 보고 정해야 한다. 너무 높으면 관련 글이 있어도 근거 부족이 나오고, 너무 낮으면 먼 글이 요약된다. 구현 때 실제 게시판 글로 "TCP" 같은 관련 주제와 "날씨" 같은 무관 주제의 점수를 재서 조정한다.
  2. 항목 수: 아주 짧은 글은 핵심이 3개가 안 될 수 있다. 검증은 1~5개를 허용하고, 프롬프트로는 3~5개를 요청한다. 1~2개로 나오는 경우가 있다.
  3. 댓글 요약(`comments_summary`)은 지금처럼 문단이다. intent의 "목록"은 본문 핵심 요약에만 적용했다. 댓글도 목록이 필요하면 범위를 넓혀야 한다.
  4. 상세 화면 [AI 요약]도 목록 모양으로 바뀐다. 같은 함수를 쓰기 때문이고, intent의 "번호 요약도 같은 모양"과 일치한다.
  5. 이 문서들은 지금 PR #2 브랜치(how-to-song-board-design) 작업 폴더에 커밋하지 않은 새 파일로만 있다. 설계 봇은 브랜치를 바꾸지 않았다. 별도 브랜치로 옮기는 일은 구현을 시작할 때(PR #2 작업과 섞이지 않게) 한다.

## 4. 완료 기준과 검증

자동화 테스트의 파일이나 함수와 기대 동작을 기록한다. 실제 호출과 모의 응답을 구분한다.

| 테스트 상황 | 확인 방법 | 테스트 위치 (파일::함수) | 실제/모의 | 기대 결과 | 검증 이유 |
| --- | --- | --- | --- | --- | --- |
| `summarize_topic` 선택지 정의 | `CHOICE_BY_NAME`, `CHOICES`, 스키마, `INTENTS`를 직접 검사 | tests/test_summary_list.py::test_summarize_topic_choice_has_no_arguments_and_summary_intent | 모의 없음(코드 검사) | 선택지가 있고 인자가 없으며 인자를 주면 거부, intent는 `summary` | 선택지 누락, 인자를 받는 스키마, intent 누락 |
| 관련도 하한 값 | `chat_agent.TOPIC_MIN_SCORE` 값 확인 | tests/test_summary_list.py::test_topic_min_score_is_spec_value | 모의 없음(코드 검사) | `0.3` | 명세와 다른 하한(값을 바꾸면 명세 3-1절과 이 테스트를 함께 고친다) |
| 번호 없는 주제 요약 요청 "TCP에 대한 내용 요약해줘" | 실제 `select_tool`에 가짜 LangChain 모델(`summarize_topic` 반환), 가짜 검색(맨 위 글 23, 0.82), 가짜 MCP로 `/api/agent/run` 호출 | tests/test_summary_list.py::test_unnumbered_topic_request_routes_to_summarize_topic | 모의(모델·검색·MCP) | 바인딩한 도구에 `summarize_topic`, `parallel_tool_calls=False`, 시스템 프롬프트에 `summarize_topic`·"주제로 요약", `retrieve(message)` 1회, MCP `summarize_thread {post_id:'23', scope:'full'}`, intent `summary` | 주제 요약이 일반 답변 경로로 새는 원래 버그, 프롬프트 문장 미변경 |
| 맨 위 점수 = 하한(정확히 0.3), 하한 + 0.25 | `select_tool`을 `summarize_topic`으로 고정, 가짜 검색 점수 조절 | tests/test_summary_list.py::test_topic_summary_at_or_above_limit_summarizes_top_post[exactly-limit, above-limit] | 모의(검색·MCP) | `summarize_thread(23, full)` 1회, 출처는 글 23 하나(hit 24·25 제외), 단계 `semantic_search` → `summarize_thread`·글 23, 실행 기록 mode `chat`·intent `summary`·도구 2개 | `>` 와 `>=` 혼동, 맨 위가 아닌 글 요약, 출처에 검색 hit 전부를 넣는 실수, 단계·기록 누락 |
| 맨 위 점수 = 하한 − 1e-9, 하한 − 0.2, hit 0개 | 위와 같음 | tests/test_summary_list.py::test_topic_summary_below_limit_or_without_hits_is_insufficient[just-below-limit, far-below-limit, no-hits] | 모의(검색·MCP) | `INSUFFICIENT_ANSWER`, MCP 호출 0회, `summary` 없음, 출처 없음, 단계 `semantic_search · 성공` 하나, intent `summary` | 먼 글을 요약해 지어내는 오류, 빈 hit에서의 예외 |
| 검색 실패(임베딩 오류) | 가짜 `retrieve`가 `model_transient`를 계속 냄 | tests/test_summary_list.py::test_topic_search_failure_skips_summary | 모의(검색·MCP) | 재시도 1회 뒤 중단, MCP 호출 0회, `partial`, "요청을 완료하지 못했습니다." | 실패한 검색 뒤 요약을 부르는 오류, 재시도 누락 |
| 요약 실패(`summarize_thread`가 `{error: invalid_schema}`) | 가짜 MCP가 오류를 돌려줌 | tests/test_summary_list.py::test_topic_summary_failure_shows_failed_step_without_sources | 모의(검색·MCP) | 단계 `semantic_search · 성공` → `summarize_thread · 글 23 · 실패`, 실패 목록에 `invalid_schema`, 출처 없음, `partial` | 실패를 숨기거나 검색 결과를 출처로 보이는 오류 |
| `body_points` 1·3·5개 | `board_mcp.summarize`에 가짜 `generate_json`(실제 `llm._parse_json` 스키마 검사 사용) | tests/test_summary_list.py::test_body_points_are_joined_as_dash_lines[1, 3, 5] | 모의(모델) | `body_summary`가 `- 항목` 줄을 `\n`으로 이은 문자열, 응답 키는 `body_summary`·`comments_summary`만, 프롬프트에 `body_points`·`3~5` | 잇기 형식 오류, 응답 키 변경, 프롬프트 누락 |
| `body_points` 0개, 6개, 빈 문자열, 공백 항목, 여러 줄 항목, 없음(null) | 같은 방식. 이웃한 올바른 값(1개·5개)이 먼저 통과하는지도 확인 | tests/test_summary_list.py::test_body_points_out_of_range_are_invalid_schema[zero-points, six-points, empty-point, blank-point, multi-line-point, missing-points] | 모의(모델) | 올바른 값은 통과, 잘못된 값은 `ModelError('invalid_schema')` | 항목 수·빈 항목 검증 누락, 경계 1·5에서의 잘못된 거부 |
| 댓글만 요약(scope `comments`) | 같은 방식, `body_points: null`과 문단 `comments_summary` | tests/test_summary_list.py::test_comment_summary_stays_a_paragraph | 모의(모델) | `body_summary` null, `comments_summary`는 받은 문단 그대로(`- ` 없음) | 댓글 요약까지 목록으로 바꾸는 범위 초과 |
| 상세 [AI 요약], "7번 글 요약해줘", 주제 요약의 같은 모양 | 실제 MCP stdio 서버(가짜 게시판·가짜 모델)로 세 경로 호출 | tests/test_summary_list.py::test_numbered_detail_and_topic_summaries_share_list_shape | 실제 stdio + 모의(모델·게시판·검색) | 세 응답 모두 `summary` 키가 `body_summary, comments_summary, scope, comment_count, source` 그대로, `body_summary`는 같은 3줄 목록, 댓글 요약은 문단, 번호 요약 단계 1개·주제 요약 단계 2개 | 경로마다 다른 모양, MCP 응답 키 변경, 번호 요약 경로 변경 |
| 요약이 아닌 학습 질문(맨 위 점수 0.05) | `select_tool`을 `semantic_search`로 고정, 낮은 점수 hit | tests/test_summary_list.py::test_general_question_ignores_topic_limit | 모의(검색·답변 모델·MCP) | 하한을 적용하지 않고 모델 답과 출처를 그대로 냄, intent `question`, MCP 호출 0회 | 하한을 `rag.retrieve`나 일반 질문에 넣는 범위 초과 |
| `GROUNDING_RULES` 문자열 | 현재 문자열과 정확히 비교 | tests/test_summary_list.py::test_grounding_rules_unchanged | 모의 없음(코드 검사) | 같음 | 일반 답변 규칙 변경 |
| RAG 비교에서 도구 선택이 `summarize_topic` | 실제 `select_tool`에 가짜 모델, 임시 DB, 가짜 공급자로 `/api/rag/compare` | tests/test_summary_list.py::test_rag_compare_topic_request_uses_search_evidence | 모의(모델·임베딩·공급자), 임시 MongoDB | 200, 의미 검색 1회(`retrieve(question)`), 네 칸 모두 생성, MCP 호출 0회 | 새 선택지 때문에 비교가 503이나 KeyError로 깨지는 회귀 |
| 기존 경로 그대로: 번호·링크 요약, 댓글 번호 요청, 일반 질문, 검색·글쓰기·중복, 실행 기록 | 기존 테스트 그대로 실행 | tests/test_chat.py::test_summary_validates_selected_id_against_current_message, ::test_numbered_korean_comment_request_routes_to_mcp, ::test_langchain_routes_standalone_learning_question, ::test_chat_tools_and_run_record_are_unchanged, ::test_actual_stdio_summary_scopes_and_search | 모의(기존 방식) | 모두 통과 | 번호 요약·일반 질문 경로 회귀 |
| RAG 비교 전체 | 기존 테스트 그대로 실행 | tests/test_rag_compare.py (전체) | 모의, 임시 MongoDB | 모두 통과 | 비교 화면 회귀 |
| 고치지 않을 파일 | `git diff --exit-code origin/how-to-song...HEAD -- static/board.js templates rag.py app.py` | 명령(pytest 아님) | 실제(저장소) | 변경 없음(종료 코드 0) | 화면 JS·템플릿·RAG·앱 변경(이번 범위 아님) |
| 실제 모델 주제 요약 모양 | `BOARD_TEST_OPENAI=1`과 `OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`이 있을 때만. 4문단 TCP 본문으로 `board_mcp.summarize(full)` | tests/test_summary_list.py::test_live_topic_summary_is_short_dash_list | 실제(OpenAI). 없으면 건너뜀 | `body_summary`가 3~5줄이고 모든 줄이 `- 내용`, 댓글 요약은 목록이 아님 | 모델이 3~5개 요청을 지키지 않거나 줄 형식이 어긋나는 오류 |
| 전체 자동 테스트 | `BOARD_TEST_MONGODB_URI`에 임시 mongod를 주고 `.venv/Scripts/python.exe -m pytest -q` | tests/ 전체 | 모의 + 임시 MongoDB(브라우저·live는 조건 없으면 건너뜀) | 실패 0 | 다른 기능 회귀 |

### 4-1. 최종 검증 기록

검증 봇이 최종 검증마다 한 줄씩 추가한다. 실패 횟수는 이 표로 센다.

| 회차 | 날짜 | PR·커밋 | 판정 (머지 가능/수정 필요) | 이유 |
| --- | --- | --- | --- | --- |
| 1 | [YYYY-MM-DD] | [링크 또는 SHA] | [판정] | [실패한 테스트·약해진 테스트 등] |

## 5. 유저 테스트 검증

사용자가 브라우저에서 따라 할 절차를 기록한다. 직접 확인한 결과에만 확인 완료를 표시한다.

| 테스트 상황 | 확인 방법 | 기대 결과 | 검증 이유 | 확인 완료 |
| --- | --- | --- | --- | --- |
| 주제 요약 | AI 도우미에 "TCP에 대한 내용 요약해줘"를 보낸다 | "본문 핵심" 아래 `- ` 로 시작하는 짧은 목록 3~5줄과 댓글 요약 문단, "참고 게시글"에 글 23 "TCP 연결 수립에서 SYN과 ACK" 하나, 단계 `semantic_search · 성공` → `summarize_thread · 글 23 · 성공` | 실제 임베딩 점수에서 하한 0.3이 관련 글을 통과시키는지, 실제 모델이 3~5줄을 지키는지, 화면이 줄바꿈 목록으로 보이는지(자동 테스트는 모의·live 조건부) | [ ] |
| 게시판에 없는 주제 요약 | "오늘 날씨에 대한 내용 요약해줘"처럼 게시판에 없는 주제로 요약을 요청한다 | "게시판 글과 댓글에서 질문에 답할 충분한 근거를 찾지 못했습니다.", 요약 없음, 단계 `semantic_search · 성공` 하나(도구 선택이 clarify면 기존 안내) | 하한 0.3이 먼 글을 걸러 내는지(실측 위험 항목 1) | [ ] |
| 번호 요약 | "7번 글 요약해줘"를 보낸다 | 본문 핵심이 `- ` 목록, 단계 `summarize_thread · 글 7 · 성공` 하나, 참고 게시글 글 7 | 번호 요약도 같은 모양인지, 번호 경로가 바뀌지 않았는지 | [ ] |
| 상세 [AI 요약] | 아무 글 상세에서 [AI 요약] 버튼을 누른다 | 본문 요약이 `- ` 목록 줄로 보이고 댓글 요약은 문단 | 같은 함수를 쓰는 상세 화면의 모양과 표시 | [ ] |
| 일반 질문 | "BFS에서 방문 표시는 언제 해?"처럼 요약이 아닌 학습 질문을 보낸다 | 지금과 같은 문단 답과 참고 게시글, 단계 `semantic_search · 성공` 하나 | 요약이 아닌 질문이 바뀌지 않았는지 | [ ] |
| 댓글 요약 | "7번 글 댓글 요약해줘"를 보낸다 | 댓글 요약이 목록이 아닌 문단으로 보임(댓글이 없으면 "아직 댓글이 없다.") | 댓글 요약은 범위 밖이라 문단 그대로인지 | [ ] |
