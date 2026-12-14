# 크래프톤 개념 노트

## 기존 Python 방식 (별도 프로필)

PowerShell에서 다음을 실행합니다. Python과 Google Chrome이 필요합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe forum_scraper.py
```

## 학습 게시판

Flask와 바닐라 JS로 만든 정글 학습 게시판입니다. 글 목록·상세·작성, 댓글 작성과 MongoDB 저장을 제공합니다. 32개 한국어 학습 글에는 각각 예시 댓글, 주차·개념 태그, 가상 작성자, 고정 UTC 날짜가 있습니다.

### 실행

Python 3.11 이상과 MongoDB Atlas 또는 로컬 MongoDB가 필요합니다. 이번 검증 환경은 Python 3.12.10, Flask 3.1.3, PyMongo 4.20.3, MongoDB 8.3.4입니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

`.env`의 `BOARD_MONGODB_URI`와 `BOARD_MONGODB_DB`를 실제 접속 정보와 DB 이름으로 바꿉니다. `.env`는 Git에서 제외됩니다. Atlas 사용 시 실행 위치의 IP 접근을 허용하고, 대상 DB에 `readWrite`와 검증기 갱신용 `dbAdmin` 권한을 부여합니다. 두 변수가 없으면 접속 전에 설정 오류로 종료합니다. 게시판 질문과 초안 점검에는 OpenAI 키와 채팅 모델 설정이 필요합니다.

```powershell
.\.venv\Scripts\python.exe -m seed
.\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1
```

브라우저에서 <http://127.0.0.1:5000>을 엽니다. 시드 명령은 새 환경에서 예시 글을 넣을 때 사용합니다. 기존 Atlas 데이터로 시연할 때는 Flask만 실행합니다. 시드 재실행은 기존 글과 댓글을 덮어쓰지 않으며 빠진 시드 ID만 복구합니다. `1`~`32`는 시드 전용이고 새 글 ID는 `33` 이상에서 원자적으로 증가합니다. 실패한 저장 때문에 번호가 비어 있을 수 있습니다.

### API와 저장 계약

| 요청 | 성공 응답 |
| --- | --- |
| `GET /api/posts` | 200 `{posts:[{id,title,author,tags,created_at}]}` |
| `GET /api/posts/<id>` | 200 `{post}` — 본문, 댓글, revision 포함 |
| `POST /api/posts` | `{title,body,tags,author?}` → 201 `{post}` |
| `POST /api/posts/<id>/comments` | `{body,author?}` → 201 `{comment}` |
| `PUT /api/posts/<id>` | `{title,body,tags,author?}` → 200 `{post}` |
| `DELETE /api/posts/<id>` | 200 `{deleted:true}` |
| `PUT /api/posts/<id>/comments/<comment_id>` | `{body,author?}` → 200 `{comment}` |
| `DELETE /api/posts/<id>/comments/<comment_id>` | 200 `{deleted:true}` |
| `POST /api/rag/ask` | `{question}` → 200 `{answer,sources:[{post_id,title}],insufficient_evidence}` |
| `POST /api/agent/run` | `{mode:"draft",title,body,post_id?}` → 200 중복 판단, 관련 글, 작성 방향, 추천 제목·태그, 도구 시도·실패 및 `run_id` |
| `POST /api/agent/run` | `{mode:"chat",message}` → 200 답변, 참고 글, 사용 도구, 실패 이유와 요청 유형별 결과. 메시지는 최대 5,000자 |
| `POST /api/agent/run` | `{mode:"summary",post_id}` → 200 해당 글의 본문·댓글 요약과 실행 결과 |

상세 화면에서 게시글과 댓글을 수정·삭제할 수 있습니다. 수정은 작성 시각과 기존 댓글을 보존하며, 게시글 삭제는 포함된 댓글도 함께 삭제합니다. 삭제 전 확인창에서 취소할 수 있습니다. 삭제된 시드 글은 시드를 재실행하면 복구됩니다. 로그인과 소유자 권한 검사가 없는 로컬 데모이므로 접속 가능한 사람은 모든 글과 댓글을 수정·삭제할 수 있습니다.

글 ID는 정규형 ASCII 숫자 문자열입니다. 작성자 생략·빈 문자열은 `익명`으로 저장합니다. 태그는 문자열 배열입니다. 제목 120자, 본문 4,000자, 댓글 500자, 작성자 40자, 태그 최대 8개·각 24자, 댓글은 글당 100개입니다. 공백 전용 제목·본문·댓글과 잘못된 JSON 타입은 거절합니다.

오류 응답은 `{error:{code,message}}`이며 입력 오류 400, 글 없음 404, 댓글 한도 409, DB 오류 500을 사용합니다. 날짜는 DB에 UTC BSON Date로 저장하고 API는 `Z`로 끝나는 ISO 8601을 반환합니다. 댓글 저장·revision 증가·기존 embedding 제거는 한 번의 원자적 갱신으로 처리합니다. 목록은 날짜 내림차순·ID 오름차순입니다. 본문과 댓글은 `textContent`로 렌더링합니다.

`board_db.py`의 `BoardDB`가 `list_posts`, `get_post`, `create_post`, `add_comment`, `update_post`, `delete_post`, `update_comment`, `delete_comment`를 제공합니다. Flask는 프로세스별 MongoClient를 재사용합니다. `mongo_schema.py`는 글·카운터 검증기와 목록·태그 인덱스를 멱등 초기화합니다.

### AI로 점검

제목과 본문을 입력하고 **AI로 점검**을 누릅니다. 의미 검색으로 후보를 찾고, 별도 MCP stdio 서버에서 최대 3개 게시글의 본문·댓글과 추천 태그를 가져옵니다. GPT는 후보가 초안의 핵심 질문에 이미 답하는지 비교하고 개선 제목을 제안합니다.

| 중복 가능성 | 판단 기준과 제안 |
| --- | --- |
| 높음 | 같은 질문에 답한 글을 확인했습니다. 해당 글에 댓글 작성을 제안합니다. |
| 낮음 | 확인한 후보 중 같은 질문에 답한 글이 없었습니다. 새 글 작성을 제안합니다. |
| 판단 보류 | 조회 실패나 시간 초과 등으로 비교를 완료하지 못했습니다. 확인하지 못한 이유를 표시합니다. |

제목과 태그는 **제목·태그 적용**을 눌러 입력란에 반영합니다. 초안이 바뀌면 다시 점검해야 적용할 수 있습니다. 저장은 **기록 저장하기**를 눌러 완료합니다. 현재 새 글과 수정 화면은 같은 폼을 사용하며, 수정 중인 글은 자기 자신과 비교하지 않습니다.

검색과 MCP 도구 시도를 합쳐 최대 6회이며, 60초 안에 완료된 제안을 표시합니다. `agent_runs`와 `agent_tool_calls`에 실행 ID로 연결된 메타데이터를 기록합니다. 질문, 초안, 댓글, 도구 응답 원문은 실행 로그에 저장하지 않습니다.

### AI 도우미와 게시글 요약

오른쪽 아래 **AI 도우미**에서 게시판 질문, 중복 확인, 제목·태그 추천, 댓글 요약을 요청할 수 있습니다. 초안 작업에는 제목과 본문을, 댓글 요약에는 `#post/7` 같은 게시글 링크나 ID를 메시지에 넣어 주세요. 화면에 표시된 대화 기록은 현재 요청과 함께 전송되지 않습니다. **AI 요약** 버튼은 현재 글의 본문과 댓글을 모두 요약합니다.

채팅은 기존 `OPENAI_CHAT_MODEL` 설정으로 LangChain 도구 선택을 실행합니다. 검색과 MCP 시도를 합쳐 최대 6회이며, 같은 입력은 일시적 오류에 한해 한 번 재시도합니다. 전체 요청은 최대 60초 안에 완료한 결과와 실패 이유를 반환합니다. 추가 정보가 필요하면 게시판 조회 없이 질문합니다. 기존 stdio 연결에는 `search_posts`와 `summarize_thread`가 추가되었습니다. 검색은 키워드, 정확한 태그, UTC 작성일 범위를 지원합니다. 날짜 범위는 시작일을 포함하고 종료일을 제외합니다.

MCP 서버 호출 메타데이터는 `mcp_tool_calls`에 기록합니다. 같은 실행 ID로 Agent 기록과 연결되며 요청과 응답 원문은 저장하지 않습니다.

현재 사용할 수 있는 AI 기능은 게시판 RAG 질문과 텍스트 초안 점검입니다. 네 가지 요청을 처리하는 Agent 채팅, 상세 요약, GPT·Gemini 비교 페이지와 로컬 로그 화면의 진행 순서는 [설계](docs/architecture.md)에 정리했습니다.

### 검증

테스트는 운영 URI로 폴백하지 않습니다. 별도 테스트 서버 또는 Atlas 테스트 클러스터의 전용 쓰기 계정을 `BOARD_TEST_MONGODB_URI`로 지정하세요. 앱 URI와 같은 문자열이면 실패합니다. 실행마다 `board_test_<uuid>` DB를 만들고 해당 DB만 정리합니다. URI 미설정 시 DB 통합 테스트는 건너뛰며 순수 데이터·설정 테스트는 실행합니다.

로컬에서 검증할 경우 `mongod`가 설치된 환경의 별도 PowerShell에서 테스트 서버를 시작합니다. 테스트를 마치면 해당 창에서 Ctrl+C를 누릅니다.

```powershell
$testDbPath = Join-Path $env:TEMP ("board-mongo-test-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $testDbPath | Out-Null
mongod --bind_ip 127.0.0.1 --port 27018 --dbpath $testDbPath
```

```powershell
$env:BOARD_TEST_MONGODB_URI='mongodb://127.0.0.1:27018'
.\.venv\Scripts\python.exe -m pytest tests/test_board.py -q
.\.venv\Scripts\python.exe -m pytest -q
node --check static/board.js
git diff --check
```

Orca가 실행 중이면 실제 브라우저 검증도 가능합니다. 이 검증은 지정한 로컬 데모에 검증용 글과 댓글을 생성하고 수정·취소·삭제를 확인합니다. 성공·실패와 관계없이 실행별 UUID로 식별한 자기 글과 생성한 탭을 정리하며, 정리 실패도 오류로 보고합니다. 저장 직후 ID 수집 전에 오류를 주입하는 회귀 테스트로 기존 글과 탭의 보존을 확인합니다.

```powershell
$env:BOARD_BROWSER_URL='http://127.0.0.1:5000'
.\.venv\Scripts\python.exe -m pytest tests/test_board_browser.py -q
```

2026-12-11 검증 결과: 실제 로컬 MongoDB의 격리 DB를 사용한 API·시드·동시 쓰기·오류 경로·수정·삭제 테스트 10개와 Orca 브라우저 정상·실패 정리 테스트 2개, 총 **12개 통과**. 시드 32개를 확인했습니다. 브라우저에서 글과 댓글 작성·수정·취소·삭제, 삭제 확인창 취소, 연속 댓글 저장, 새로고침 후 보존과 삭제 유지, HTML 문자열의 텍스트 표시, 글 이동 시 댓글 초안 초기화, 모바일 가로 넘침 여부를 확인했습니다. 독립 코드 검토에서 발견한 태그 인코딩·댓글 초안·dotenv 검사 순서 문제를 수정했습니다. 배운 점은 `docs/lessons.md`에 기록했습니다.

## 모델 호출과 검색 청크

`rag.build_chunks(post)`는 게시글을 `post_id`, `revision`, `chunk_no`, `title`, `text`를 담은 청크로 변환합니다. 제목·태그 머리말은 구분자 포함 최대 120자, 청크는 머리말과 겹침 포함 최대 800자입니다. 단락과 댓글 경계에서 먼저 나누고 앞 청크의 본문·댓글 끝부분을 최대 100자 겹칩니다. 허용되는 최대 본문과 댓글은 128개 이하의 청크에 순서대로 보존합니다.

`llm.embed(texts)`는 입력 순서대로 1536차원의 유한한 비영 벡터를 반환합니다. `llm.generate_json(instructions, data)`는 OpenAI Responses API의 JSON 모드에서 받은 객체를 반환합니다. `response_model=MyModel`을 키워드로 전달하면 Pydantic이 응답의 필수 필드와 타입을 엄격하게 검사합니다. 호출 실패는 `ModelError`의 `code`, `message`, `status`로 전달합니다. SDK 타임아웃은 20초이며 재시도는 SDK의 재시도 대상 오류에 대해 최대 1회입니다.

OpenAI 설정은 셸 환경 변수가 저장소 루트의 `.env`보다 우선합니다. 모델 호출 시 `OPENAI_API_KEY`가 필요합니다. 생성에는 Responses API의 JSON 모드를 지원하는 `OPENAI_CHAT_MODEL`을 지정합니다. `OPENAI_EMBEDDING_MODEL`의 기본값은 1536차원 `text-embedding-3-small`입니다. 모듈 가져오기와 게시판 실행은 키 없이 가능합니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest tests/test_rag.py -q

# 아래 블록은 실제 OpenAI 호출에 동의할 때 실행합니다.
$env:BOARD_TEST_OPENAI='1'
.\.venv\Scripts\python.exe -m pytest tests/test_live_llm.py -k provider -v -rs
Remove-Item Env:BOARD_TEST_OPENAI
```

실제 공급자 테스트는 `BOARD_TEST_OPENAI=1`일 때만 실행합니다. API 키 미설정 시 두 테스트를 건너뛰며 채팅 모델만 미설정이면 생성 테스트를 건너뜁니다. 설정 후 발생한 호출 실패는 테스트 실패로 기록합니다.

공식 참고 문서 · [OpenAI Python SDK](https://github.com/openai/openai-python) · [임베딩](https://developers.openai.com/api/docs/guides/embeddings) · [구조화 응답과 JSON 모드](https://developers.openai.com/api/docs/guides/structured-outputs)

## 게시판 RAG 질문

**AI 채팅** 패널에 1~1,000자의 질문을 입력하세요. 현재 패널은 게시판 RAG 질문을 처리합니다. 답변 아래 출처 제목을 누르면 해당 글을 엽니다. 공백만 입력하면 400을 반환합니다. 모델 호출이나 질문 처리 도중의 글 변경으로 답변을 완료할 수 없으면 503을 반환하며 다시 질문할 수 있습니다. 근거가 부족하면 200과 함께 `insufficient_evidence: true` 및 안내를 반환합니다.

`posts.embedding`에는 `revision`, `model`, `dimensions`, `chunk_version`, `chunks`를 저장합니다. 청크는 최대 128개이며 각 청크에는 번호, 원문과 1536차원 벡터가 들어갑니다. 질문을 받으면 메타데이터를 조회해 갱신 대상 글의 제목·본문·태그·댓글만 불러옵니다. 여러 글의 청크를 모아 요청당 최대 128개, UTF-8 기준 256 KiB까지 임베딩합니다. 읽은 revision이 현재 값일 때만 저장합니다. 저장이 경합하면 최신 글로 한 번 다시 시도하고, 갱신 중 삭제된 글은 건너뜁니다. 캐시가 비어 있을 때 질문이 동시에 들어오면 같은 갱신 작업이 중복될 수 있습니다.

현재 revision 및 설정에 맞는 청크를 정확 코사인 유사도로 비교해 상위 4개를 선택합니다. 동점은 글 ID 문자열과 청크 번호 순으로 정렬합니다. 모델에 제공한 글에서 모델이 인용한 출처를 글 단위로 한 번씩 표시하며 답변 직전에 제공한 글의 revision을 확인합니다. 약 32개 글 규모를 대상으로 전수 비교합니다.

격리 DB에서 `python -m pytest tests/test_rag.py -q`로 순위, 출처, 근거 부족, 갱신과 경합을 확인합니다. Claude 독립 검증에서 전용 `BOARD_TEST_MONGODB_URI`를 지정하고 `BOARD_TEST_OPENAI=1`을 설정한 뒤 다음을 실행합니다.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_live_llm.py -k rag -v -rs
Remove-Item Env:BOARD_TEST_OPENAI
```

Q1은 BFS 방문 표시 시점의 이유와 7번 글 출처를 확인합니다. Q2는 스레드 문맥 교환 평균 실측값을 묻고 근거 부족 응답을 확인합니다.

## RAG 비교

게시판 상단의 **RAG 비교**(`GET /rag/compare`)에서 같은 질문을 GPT와 Gemini에 각각 게시판 근거를 넣고 빼서 보낼 수 있습니다. GPT에는 `OPENAI_API_KEY`·`OPENAI_CHAT_MODEL`, Gemini에는 `GEMINI_API_KEY`·`GEMINI_CHAT_MODEL`을 설정하세요. 두 생성 모델은 Chat Completions의 `json_object` 형식을 지원해야 합니다. 게시판 근거 검색에는 기존 OpenAI 임베딩 설정을 씁니다.

- `POST /api/rag/compare`에 `{question}`을 보내면 `intent`, `notice`, `evidence`, `cells`를 반환합니다. AI 도우미와 같은 도구 선택으로 근거를 한 번 모으고 네 칸을 동시에 호출합니다. 게시글 번호나 링크를 지정한 요약은 해당 글을 사용합니다. 댓글만 요청하면 댓글만 사용합니다. 없는 게시글은 단독 두 칸만 호출합니다. 결과는 화면에 표시하고 실행 메타데이터는 `compare` 모드로 기록합니다.
- `POST /api/rag/compare/cell`에 `{question, model, rag, evidence}`를 보내면 해당 칸만 `{cell}`로 반환합니다. RAG 재시도는 첫 응답의 `post_id`·`chunk_no`·`revision`·`scope`로 저장된 근거를 읽습니다. `chunk_no: null`은 글 단위 근거입니다. 게시글이나 청크가 바뀌어 동일한 근거를 쓸 수 없으면 409 `rag_revision_changed`를 반환합니다.

## 실행 로그

`GET /logs`에서 최근 실행 100건과 실행별 에이전트·MCP 호출을 읽을 수 있습니다. 목록 필터는 `?status=ok|partial|timed_out`, 상세는 `?run=<run_id>`를 사용합니다. 시작 시각은 서버 로컬 시간으로 표시합니다. 이 페이지는 접속 주소가 `127.0.0.1` 또는 `::1`일 때만 열립니다. 루프백으로 연결하는 리버스 프록시를 통해 페이지를 외부에 노출하면 이 주소 제한이 무력화됩니다.

위의 격리 MongoDB 테스트 서버를 사용해 두 기능을 검증합니다. Gemini 실호출 테스트는 `BOARD_TEST_OPENAI=1`과 Gemini 키·모델명이 설정됐을 때만 실행합니다.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_rag_compare.py tests/test_logs.py tests/test_live_llm.py::test_provider_gemini_chat_json_object -q -rs
```

