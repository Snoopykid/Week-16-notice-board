# 크래프톤 개념 노트

## 프로젝트 소개

정글 학습 내용을 글과 댓글로 남기고, 게시판 근거로 질문에 답하는 AI 도우미를 함께 쓰는 로컬 데모이다. 글과 댓글을 핵심 목록으로 요약하고, 글 번호 없이 주제로 요약을 부탁하면 가장 관련 높은 글 하나를 찾아 요약한다. 새 글의 중복 가능성을 점검해 제목·태그를 추천한다. RAG 비교 화면에서는 같은 질문을 GPT와 Gemini에 근거 제공 여부를 바꿔 보낼 수 있다. 댓글과 주차·개념 태그가 포함된 한국어 예시 글 32개를 제공한다.

## 사용 기술

| 영역 | 기술 |
| --- | --- |
| 화면 | Jinja, 바닐라 JavaScript, CSS |
| 서버·DB | Python, Flask, PyMongo, MongoDB |
| AI | OpenAI SDK, GPT, Gemini(OpenAI 호환 API), LangChain, Pydantic |
| 도구·테스트 | MCP Python SDK(stdio), pytest, Playwright |

## 실행 방법과 환경 변수

Python 3.11 이상과 Atlas 또는 로컬 MongoDB를 준비한다. 검증은 Windows 11, Python 3.12.10에서 진행했다. 프로젝트 루트의 PowerShell에서 실행한다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

아래 값을 `.env` 또는 셸에 설정한다. 셸 설정이 우선하며 `.env`는 Git에서 제외된다. Atlas 사용 시 실행 환경의 IP를 허용하고 DB 계정에 데이터 읽기·쓰기 및 스키마 검증기 설정 권한을 부여한다.

| 변수 | 용도 |
| --- | --- |
| `BOARD_MONGODB_URI`, `BOARD_MONGODB_DB` | 필수. MongoDB 접속 주소와 DB 이름 |
| `OPENAI_API_KEY`, `OPENAI_CHAT_MODEL` | 게시판 AI 기능의 API 키와 채팅 모델 |
| `OPENAI_EMBEDDING_MODEL` | 1536차원 임베딩 모델. 기본값은 `text-embedding-3-small` |
| `GEMINI_API_KEY`, `GEMINI_CHAT_MODEL` | 비교 화면의 Gemini 칸에 사용할 키와 모델 |
| `BOARD_TEST_MONGODB_URI` | 앱 DB와 분리한 테스트 전용 접속 주소 |
| `BOARD_TEST_OPENAI` | `1`로 설정하면 자동 테스트에서 OpenAI·Gemini 실호출 허용 |
| `BOARD_BROWSER_URL`, `ORCA_CLI_COMMAND` | 브라우저 테스트 대상 로컬 서버 주소와 Orca CLI 명령(기본값 `orca`) |

비교 화면의 두 생성 모델은 Chat Completions의 `json_object` 응답 형식을 지원해야 한다.

```powershell
.\.venv\Scripts\python.exe -m seed  # 새 DB에 예시 글을 넣을 때
.\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1
```

<http://127.0.0.1:5000>을 연다. 시드는 기존 글을 덮어쓰지 않고 빠진 시드 ID를 복구한다. Flask가 MCP 서버를 첫 도구 호출 때 시작한다.

테스트는 별도 MongoDB에서 실행마다 `board_test_<uuid>` DB를 만들고 정리한다. 테스트 서버가 27018 포트로 실행 중일 때의 예시이다.

```powershell
$env:BOARD_TEST_MONGODB_URI = 'mongodb://127.0.0.1:27018'
.\.venv\Scripts\python.exe -m pytest -q -rs
```

## 웹 화면 설명

| 화면 | 주소 | 하는 일 |
| --- | --- | --- |
| 글 목록 | `/` | 최신순 학습 글 목록(한 줄에 글 하나씩 놓는 가로 카드). 상단에 글쓰기, RAG 비교, 실행 로그 링크 |
| 글 상세 | `/#post/<id>` | 본문과 댓글 보기, 댓글 작성·수정·삭제, 글 수정·삭제, **AI 요약**(본문 핵심 목록+댓글 요약) |
| 글쓰기·수정 | `/#write`, `/#edit/<id>` | 제목·본문·태그 입력, **AI로 점검**(중복 판단, 관련 글, 추천 제목·태그와 적용 버튼) |
| AI 도우미 | 오른쪽 아래 패널 | 게시판 질문, 글 검색, 중복 확인, 제목·태그 추천, 글·댓글 요약, 주제 요약을 한 입력창에서 요청 |
| RAG 비교 | `/rag/compare` | 질문 한 번으로 GPT+RAG, GPT 단독, Gemini+RAG, Gemini 단독 네 칸을 나란히 표시. 질문 전에도 빈 카드 4개를 보이고 요청 중에는 찾는 중 상태로 바꿈. 실패한 칸만 다시 시도 |
| 실행 로그 | `/logs` | 에이전트 실행 목록(상태 필터)과 실행별 에이전트·MCP 호출 기록. 로컬 접속(`127.0.0.1`, `::1`)에서만 열림 |

## API 목록

| 요청 | 설명 |
| --- | --- |
| `GET /api/posts` | 글 목록 |
| `GET /api/posts/<id>` | 글 상세(본문, 댓글, revision) |
| `POST /api/posts` | 글 작성 `{title, body, tags, author?}` |
| `PUT /api/posts/<id>` | 글 수정 |
| `DELETE /api/posts/<id>` | 글 삭제(댓글 포함) |
| `POST /api/posts/<id>/comments` | 댓글 작성 `{body, author?}` |
| `PUT /api/posts/<id>/comments/<comment_id>` | 댓글 수정 |
| `DELETE /api/posts/<id>/comments/<comment_id>` | 댓글 삭제 |
| `POST /api/rag/ask` | 게시판 근거 답변 `{question}` → `{answer, sources, insufficient_evidence}` |
| `POST /api/agent/run` | 에이전트 실행. `mode`가 `chat`(`message`), `summary`(`post_id`), `draft`(`title`, `body`, `post_id?`) |
| `POST /api/rag/compare` | RAG 비교 `{question}` → `{intent, notice, evidence, cells}` |
| `POST /api/rag/compare/cell` | 한 칸 재시도 `{question, model, rag, evidence, intent?}` → `{cell}`. `intent`가 `summary`이면 RAG 칸을 요약 목록으로 답함 |
| `GET /rag/compare`, `GET /logs` | 비교 화면, 실행 로그 화면(HTML) |

오류는 `{error: {code, message}}` 형식이다. 주요 상태 코드는 입력 오류 400, 글 없음 404, 비교 근거 변경 409, DB 오류 500, 모델 오류 503이다.

## 데이터 구조

MongoDB 컬렉션 다섯 개를 쓴다. `posts`와 `counters`에는 스키마 검증기가 걸려 있다.

| 컬렉션 | 주요 필드 | 용도 |
| --- | --- | --- |
| `posts` | `_id`(숫자 문자열), `title`, `body`, `author`, `tags`, `created_at`, `revision`, `comments[]`(`id`, `author`, `body`, `created_at`), `embedding` | 글과 댓글. `revision`은 글·댓글이 바뀔 때마다 1씩 증가 |
| `posts.embedding` | `revision`, `model`, `dimensions`, `chunk_version`, `chunks[]`(`chunk_no`, `text`, `vector`) | RAG 검색용 청크와 1536차원 벡터. 글 revision과 같을 때만 유효 |
| `counters` | `_id: 'posts'`, `seq` | 새 글 ID 발급(시드 1~32, 새 글은 33부터) |
| `agent_runs` | `_id`(run_id), `mode`, `intent`, `started_at`, `status`(`ok`/`partial`/`timed_out`), `duration_ms`, `tool_count`, `failure_codes` | 에이전트 실행 한 건 |
| `agent_tool_calls` | `run_id`, `order`, `tool`, `post_id`, `retry`, `status`, `error`, `duration_ms` | 에이전트 쪽 도구 호출 |
| `mcp_tool_calls` | `run_id`, `tool`, `post_id`, `started_at`, `duration_ms`, `status`, `error` | MCP 서버 쪽 도구 호출 |

질문, 초안, 댓글, 도구 응답 원문은 실행 기록에서 제외한다. 단독 RAG 질문(`/api/rag/ask`)은 이 실행 로그의 대상에서 제외된다.

## RAG 구현 방식

1. **청크 만들기**(`rag.build_chunks`): 제목·태그 머리말(최대 120자)에 본문과 댓글을 이어 붙여 최대 800자 청크로 나눈다. 단락과 댓글 경계에서 먼저 나누고, 앞 청크 끝 100자를 겹친다. 글당 최대 128개이다.
2. **임베딩 갱신**(`RAG._refresh`): 검색 시 글의 revision이나 색인 설정이 달라진 글의 임베딩을 갱신한다(`text-embedding-3-small`, 1536차원). 배치당 최대 128청크·256 KiB로 묶고, 읽은 revision이 그대로일 때만 저장한다.
3. **검색**(`RAG.retrieve`): 질문 벡터와 모든 유효 청크의 코사인 유사도를 Python에서 정확히 계산해 상위 4개를 고른다. 약 32개 글 규모라 전수 비교로 충분하다.
4. **답변**(`RAG.answer_from_hits`): 청크를 인용 데이터로 넘기고 GPT가 `answer`, `source_ids`, `insufficient_evidence`를 JSON으로 돌려준다. 실제로 넘긴 글에 있는 출처만 남기고, 근거가 부족하거나 답이 비면 "충분한 근거를 찾지 못했습니다"로 바꾼다. 답변 직전에 근거 글의 revision이 바뀌었으면 다시 질문하라고 안내한다.
5. **RAG 비교**: AI 도우미와 같은 도구 선택으로 근거를 한 번 모은다. 게시글 번호가 있으면 지정한 글과 범위를 읽고, 일반 질문은 의미 검색 결과를 쓴다. 키워드·태그 검색과 초안 요청은 각각 목록 검색과 관련 글 조회로 근거를 모은다. 주제 요약 요청은 의미 검색 맨 위 글 하나(점수 0.3 이상)를 근거로 쓰고, 그런 글이 없으면 두 RAG 칸에 "관련된 게시글을 찾지 못했습니다."를 보인다. 같은 근거로 GPT와 Gemini를 각각 근거 있음·없음으로 호출한다. 요약 요청(intent `summary`)이면 근거를 쓰는 두 칸은 핵심 3~5개를 한 줄씩 쓴 목록으로 답한다.

## MCP tool 목록

Flask가 처음 필요할 때 MCP 서버(`board_mcp.py`)를 stdio로 띄우고 연결을 재사용한다. 모든 도구는 `run_id`를 받아 `mcp_tool_calls`에 기록한다.

| 도구 | 입력 | 결과 |
| --- | --- | --- |
| `get_post` | `post_id` | 글(id, title, body, tags, revision)과 댓글 본문 목록 |
| `search_posts` | `keyword`, `tag`, `date_from`, `date_to`(하나 이상) | 조건에 맞는 글 최대 10개. 날짜는 UTC, 종료일 제외 |
| `suggest_tags` | `title`, `body` | GPT가 고른 태그 최대 8개(각 24자) |
| `summarize_thread` | `post_id`, `scope`(`full`/`comments`) | 본문 핵심 1~5줄 목록(`- 항목`, 프롬프트는 3~5개 요청), 댓글 요약, 댓글 수, 출처 |

실패하면 예외 대신 `{error: <code>}`를 돌려준다.

## Agent 처리 흐름

- **AI 도우미 채팅**(`chat_agent.run_chat`)
  1. 도구 선택: "7번 글 댓글 요약"처럼 정해진 형식은 규칙으로, 나머지는 LangChain이 GPT에게 도구 하나를 고르게 한다(`semantic_search`, `search_posts`, `suggest_tags`, `check_duplicate`, `summarize_thread`, `summarize_topic`, `clarify`).
  2. 실행: 고른 도구에 따라 RAG 검색이나 MCP 도구를 부르고 GPT로 답을 만든다. 정보가 빠졌거나 게시판과 무관하면 도구를 부르지 않고 다시 묻는다(`clarify`).
  3. 주제 요약: 글 번호·링크 없이 주제로 요약을 요청하면 `summarize_topic`을 고른다. 의미 검색 맨 위 글의 점수가 0.3 이상이면 그 글 하나를 MCP `summarize_thread`(본문+댓글)로 요약하고, 아니면 출처 없이 "관련된 게시글을 찾지 못했습니다."로 답한다. "그 글 요약해줘"처럼 주제도 번호도 없으면 글 번호를 되묻는다.
  4. 제어: 검색과 MCP 호출을 합쳐 최대 6회, 전체 60초이다. 일시적 실패(시간 초과 등)만 같은 입력으로 한 번 재시도하고 `retry: true`로 기록한다.
  5. 결과: 답변, 출처, 사용한 도구, 실패 이유를 돌려주고 `agent_runs`·`agent_tool_calls`에 기록한다. 실패가 있으면 `partial`, 시간 초과면 `timed_out`이다.
- **AI로 점검**(`draft_agent.review_draft`): 고정 순서로 실행한다. 제목·본문으로 의미 검색 → 서로 다른 후보 글 최대 3개를 MCP `get_post`로 조회 → MCP `suggest_tags` → GPT가 중복 여부(높음/낮음/보류)와 개선 제목을 판단한다. 같은 6회·60초 제한을 공유한다.
- **AI 요약**: 상세 화면 버튼은 `summary` 모드로 MCP `summarize_thread`(본문+댓글)를 부른다. 본문 요약은 채팅 요약과 같은 핵심 목록 모양이다.

## 통합 시나리오 실행 결과

2026-12-15, 코드 `4d1e552`와 Atlas 게시판 DB(글 34개)에서 확인했다. 글쓰기 화면에서 제목 `문맥 교환 비용이 궁금해요`와 레지스터·캐시·TLB가 전환 비용에 미치는 영향을 묻는 본문으로 **AI로 점검**을 실행했다. 초안은 저장하지 않았다.

| 실행 순서 | 도구 | 대상 | 소요 시간 |
| --- | --- | --- | --- |
| 1 | `semantic_search` | 초안 | 5,047 ms |
| 2 | MCP `get_post` | 17번 | 3,938 ms |
| 3 | MCP `get_post` | 16번 | 15 ms |
| 4 | MCP `get_post` | 15번 | 16 ms |
| 5 | MCP `suggest_tags` | 초안 | 4,219 ms |

전체 실행은 약 15.2초였고 5회 호출이 모두 성공했다. **중복 가능성 높음**으로 판단해 CPU 상태와 TLB 무효화를 설명하는 17번 글에 댓글로 질문할 것을 제안했다. 추천 제목과 태그, 적용 버튼이 함께 표시됐다. 별도 API 실행에서도 같은 글과 중복 판단을 확인했다.

## 테스트 질문 5개와 결과

같은 Atlas DB에서 실제 실행한 결과이다. 비교 화면의 설정 모델은 `gpt-5.4-mini`, `gemini-3.5-flash-lite`였다.

| 질문 | 경로 | 관찰 결과 |
| --- | --- | --- |
| BFS에서 방문 표시는 큐에 넣을 때 하나요, 꺼낼 때 하나요? 이유도 알려 주세요. | AI 도우미 → `semantic_search` | 7번 글을 인용해 큐에 넣을 때 표시하면 중복 삽입을 막을 수 있다고 답했다. |
| #post/12 글의 댓글을 요약해 주세요. | AI 도우미 → `summarize_thread` | 12번 글의 댓글 1개를 요약했다. 종료 경로마다 여전히 소유한 자원을 확인해야 한다는 의견이었고, 본문 요약 필드는 비었다. |
| 15주차 태그가 붙은 글을 찾아 주세요. | AI 도우미 → `search_posts` | 해당 태그를 가진 31·30·29·28번 글을 모두 반환했다. |
| 쿠버네티스에서 파드 오토스케일링은 어떻게 설정하나요? | `POST /api/rag/ask` | 출처 없이 근거 부족을 반환했다(`insufficient_evidence: true`). |
| 다익스트라에서 거리 갱신은 언제 하나요? | RAG 비교 → 도구 선택 → `semantic_search` | 네 칸 모두 더 짧은 경로를 찾으면 갱신한다고 답했다. 근거를 제공한 두 칸은 8번 글을 인용했다. |

별도 로컬 MongoDB에서 시드 32개와 재실행을 확인했고, 자동 테스트는 **277개 통과, 6개 건너뜀**이었다. 건너뛴 항목은 자동 브라우저 테스트 2개와 자동 모델 실호출 테스트 4개이다. 시연과 다섯 질문에서는 실제 DB와 모델을 사용했다. macOS/Linux 실행, 새 `.env`를 복사해 설정하는 경로(검증은 셸 변수 사용), Atlas 시드 실행은 이번 검증 범위에 포함되지 않았다.

## 구현하며 배운 점

- 유사도로 중복 후보를 좁힌 뒤 본문과 댓글을 읽어 초안의 핵심 질문에 이미 답했는지 확인했다. 후보 조회가 실패하면 판단을 보류한다.
- 글 하나의 여러 청크가 상위 결과를 차지할 수 있어 후보를 글 단위로 모은다. 모든 청크에 제목·태그를 넣어 본문 중간과 댓글에도 글의 맥락을 남겼다.
- 글·댓글 수정과 임베딩 무효화를 함께 처리하고, 임베딩 저장과 답변 반환 전에 revision을 다시 확인한다.
- 모델에는 도구 선택이나 판단을 맡기고, 코드에서 실출처·호출 한도·재시도를 확인한다. 로그에는 원문 대신 오류 코드와 호출 순서를 남겨 부분 실패를 추적할 수 있게 했다.
- 같은 검색 근거를 두 모델에 넘기고 재시도 때도 DB에서 근거를 읽어 비교 조건을 맞췄다. 근거 부족과 빈 답변에도 화면에서 확인할 수 있는 상태가 필요했다.

## 한계점과 개선 아이디어

| 한계 | 개선 아이디어 |
| --- | --- |
| 코사인 유사도를 전수 계산하고 요청 중 색인을 갱신해 데이터가 늘면 검색이 느려질 수 있다. | 벡터 인덱스와 백그라운드 임베딩을 적용하고 키워드 결합 검색을 평가한다. |
| 코드가 출처 ID의 유효성을 확인해도 정답이 근거에 있는지는 모델 판단에 의존한다. | 답변에 근거 문장을 포함하고 원문과 대조한다. |
| 채팅은 도구 하나를 선택하며 대화 이력이 없어 복합 요청이나 지시어 처리에 제약이 있다. | 호출 한도 안에서 도구를 연쇄 실행하고 현재 글 ID를 함께 전달한다. |
| 데모는 로그인 없이 동작하며 실행 로그는 루프백 주소 검사에 의존한다. | 배포 환경에서는 사용자 인증과 글·로그 접근 권한을 구현한다. |
