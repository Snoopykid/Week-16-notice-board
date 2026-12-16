# 학습 포럼

Flask, PostgreSQL, 바닐라 TypeScript와 fetch로 만드는 학습 게시판입니다. Day 2는 OpenAI 연결과 pgvector용 RAG 문서 색인, Day 3는 색인을 이용한 브라우저 질의응답을 다룹니다.

## 실행 방법

필요 도구: Python 3.10 이상, Node.js/npm, Docker Desktop 및 Compose. Docker Desktop이 실행 중이어야 합니다. 다음 명령은 프로젝트 루트의 PowerShell에서 실행합니다.

```powershell
docker compose up -d --wait
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install
npm run build
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe app.py
```

브라우저에서 http://127.0.0.1:5000/ 을 엽니다. 기본 DB 접속 주소는 로컬 전용 `postgresql://board:board@localhost:5432/board`이며, 다른 DB를 사용하려면 실행 전에 `$env:DATABASE_URL = "postgresql://사용자:비밀번호@호스트:5432/DB명"`을 설정합니다. 기본 비밀번호는 로컬 개발 전용입니다. DB 데이터는 Docker 볼륨에 보존됩니다.

`seed.py`는 스키마를 생성하고 예시 글 30개를 추가하며, 다시 실행해도 같은 시드 글을 중복 생성하지 않습니다. pgvector가 포함된 PostgreSQL 이미지를 사용하지만 확장 활성화와 벡터 저장은 Day 2에서 진행합니다.

## 화면과 API

게시판 목록에서 제목·본문·작성자 검색과 태그 필터를 사용할 수 있습니다. 더 보기 또는 목록 끝에서 휠을 두 번 내리면 다음 20개 글이 표시됩니다. 작성 화면의 **AI로 점검**은 유사 글과 제목·태그를 제안합니다. 상세 화면의 **AI 요약**은 본문과 댓글을 요약합니다. 사이드바에는 출처를 기록하는 RAG 채팅과 별도의 도구 기반 **게시판 Agent**가 있습니다. 작성자는 로그인 없이 입력한 표시 이름입니다.

| Method | 경로 | 기능 |
| --- | --- | --- |
| GET | `/api/posts?page=1&q=검색어&tag=태그` | 게시글 목록 |
| GET | `/api/posts/<id>` | 게시글과 댓글 |
| POST | `/api/posts` | 글 작성: title, body, author, tags 배열 |
| POST | `/api/posts/<id>/comments` | 댓글 작성: author, body |
| GET | `/api/rag/scope` | 현재 D 색인의 검색 범위 |
| GET | `/api/rag/chats`, `/api/rag/chats/<id>` | 이전 대화 목록과 상세 |
| POST | `/api/rag/ask` | 출처 있는 RAG 대화 |
| POST | `/api/agent/run` | 자료 질문, 중복 검토, 제목·태그 제안, 글·댓글 요약 |

자세한 과제 목표는 [과제 요약](docs/assignment-overview.md), 일차별 계획은 [Day 1 목표](docs/goals/day-1.md)를 참고하세요.

포럼 데이터 수집은 [URL 수집과 사이트별 본문 추출 안내](docs/scraper.md)를 참고하세요.

수집한 게시글의 가져오기 대상은 `python import_forum.py chrome-extension/forum_output/forum_bodies_final.json`으로 확인합니다. DB 백업 후 같은 명령에 `--apply`를 추가하면 대상 글을 가져오고 예시 시드를 교체합니다. 원문 댓글이 수집되지 않은 글은 상세 화면에 해당 상태를 표시합니다.

## 검증

DB가 실행 중이고 시드가 입력된 상태에서 `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`를 실행합니다. 설치된 Chrome을 사용하는 화면 점검은 `.\.venv\Scripts\python.exe -m tests.browser_smoke`로 실행합니다.

## 데이터 구조

`posts`와 `comments`에는 게시판 데이터가, `tags`와 `post_tags`에는 태그가 저장됩니다. `imported_posts`는 게시글 ID를 원문과 연결합니다. `rag_openai_chunks`는 글 ID별 색인 청크와 벡터를, `rag_chats`와 `rag_turns`는 출처와 작업 기록을 포함한 대화를 보관합니다. `agent_runs`는 요청 유형과 응답, 호출한 도구 및 실행 기록을 보관합니다.

## Day 2 · 연결과 게시글 색인

과제 일정에서 Day 2는 LLM 연결과 RAG 준비까지다. 게시글을 청크로 나누고 pgvector에 저장하며, 갱신과 재실행을 검증한다. Day 3는 그 색인으로 질문을 검색하고 출처가 있는 답변을 보여준다. 현재 연결 확인과 D 색인은 OpenAI를 사용한다. 초기 문자 기반 색인 실험은 Gemini Embedding 2의 768차원 출력으로 재현할 수 있다. `DATABASE_URL`은 게시판과 공유한다.

```powershell
# 프로젝트 가상환경에 의존성을 설치합니다.
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe rag_index.py --smoke
# 게시판 PostgreSQL이 실행 중인 상태에서 적용합니다.
.\.venv\Scripts\python.exe rag_index.py --init
.\.venv\Scripts\python.exe rag_index.py
```

프로젝트 루트의 `.env`에 연결 확인용 `OPENAI_API_KEY`를 설정합니다. 초기 Gemini 색인 명령의 키는 `LLM-API-KEY` 또는 `GEMINI_API_KEY`입니다. Flask와 색인 명령은 같은 파일을 읽으며, 같은 이름의 프로세스 환경 변수가 우선합니다.

기본 실행은 게시글 및 청크 수만 출력합니다. `--smoke`는 고정된 한국어 테스트 문장만 전송합니다. `--apply`는 실제 글과 댓글 텍스트를 Google에 전송하므로 외부 처리가 허용된 데이터에 사용합니다. 작성자 필드와 원문 URL 메타데이터는 전송하지 않으며, 본문에 직접 포함된 문자열은 청크에 들어갑니다. [Gemini 데이터 처리 약관](https://aistudio.google.com/docs/terms)

현재 D 전체 색인은 `python index_imported.py`로 준비합니다. 실제 OpenAI API와 격리된 PostgreSQL에서 테스트 댓글을 추가했을 때 새 댓글 청크 1개만 임베딩되고, 같은 상태로 재실행하면 신규 임베딩이 0개인 것을 확인했습니다. 브라우저 재현 명령의 기본 모드는 합성 글과 댓글만 사용하고 임시 DB를 정리합니다.

2026-12-15 전체 D 색인을 검증했습니다. 수집 글 298개를 OpenAI 토크나이저로 분할한 청크 1,051개가 모두 768차원으로 저장됐으며 테스트 댓글 청크는 0개입니다. 당시 게시판의 실제 댓글은 0개였습니다. 동일 데이터 재실행에서 신규 임베딩과 색인 변경이 모두 0건이고, 모의 429 오류가 실패로 기록되는 것도 확인했습니다.

```powershell
# 단일 게시글을 검증할 때는 34를 실제 테스트용 게시글 번호로 바꿉니다.
.\.venv\Scripts\python.exe rag_index.py --apply --post-id 34
# 전체 게시판 색인 또는 새 글과 댓글 반영
.\.venv\Scripts\python.exe rag_index.py --apply
```

본문과 댓글은 각각 최대 1,000자 단위로 자르고 인접 청크는 최대 120자를 겹칩니다. 청크마다 제목과 태그를 포함합니다. `rag_chunks`의 `post_id`는 게시글 상세 주소 `/#/posts/<id>`에 연결되고, 댓글 청크는 `comment_id`도 보존합니다. 글과 댓글 추가 후 색인 명령을 다시 실행하면 변경된 청크만 임베딩합니다. 실패한 게시글은 트랜잭션이 롤백되며 같은 명령을 재실행할 수 있습니다. 모델을 바꾸면 행의 모델 이름 차이로 다시 생성합니다. 출력 차원도 변경할 경우에는 열 타입 마이그레이션이 필요합니다.

Google의 표준 유료 요금표 기준으로 100만 토큰당 Flash-Lite는 입력 $0.30, 출력 $2.50이고 Embedding 2는 텍스트 입력 $0.20입니다. 무료 할당량과 모델 접근은 프로젝트에 따라 달라집니다. [공식 요금표](https://aistudio.google.com/docs/pricing)

## Day 3 · OpenAI 게시판 질의응답

기존 프로젝트 가상환경에서 `npm run build`, `python rag_index.py --init`, `python app.py` 순으로 실행합니다. 게시판의 **새 채팅**에서 질문하고 **이전 대화**에서 출처와 작업 기록을 다시 엽니다. 전체 수집 글의 OpenAI 전송이 허용된 환경에서는 `python index_imported.py`로 색인합니다. 전체 벡터가 완성되면 해당 설정의 수집 글 색인을 한 트랜잭션으로 교체합니다. 중단 뒤에는 같은 명령으로 OpenAI 벡터 체크포인트를 재사용합니다.

D는 OpenAI 임베딩 모델의 토크나이저로 입력 1,000토큰과 약 130토큰 겹침을 사용합니다. 전체 색인에는 수집 글과 DB에 저장된 실제 댓글이 들어갑니다. 검색은 `text-embedding-3-small`의 768차원 벡터를 exact cosine으로 비교해 청크 10개에서 최대 5개 글의 근거를 전달합니다. 생성과 질문 재구성은 `gpt-5.6-luna`의 Responses API를 사용합니다. 답변의 청크 ID를 검색 후보와 대조한 뒤 제목과 링크를 서버에서 붙입니다. 작성자 순위 판정에는 게시판 전체 집계가 필요합니다.

환경 변수는 `OPENAI_LLM_MODEL`, `OPENAI_EMBEDDING_MODEL`, `OPENAI_EMBEDDING_DIMENSIONS`, `OPENAI_MAX_OUTPUT_TOKENS`, `OPENAI_REASONING_EFFORT`, `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP`, `RAG_CHUNK_TOP_K`, `RAG_POST_TOP_K`입니다. 모델·차원·청킹 설정이 달라지면 해당 설정의 색인을 새로 준비합니다. 이전 Gemini 벡터는 별도 테이블에 보존됩니다.

실제 글이나 댓글을 D 색인에 갱신하려면 외부 처리가 허용된 글 번호를 골라 `python rag_index.py --refresh-d --post-id 291`의 번호를 바꿔 실행합니다. 이 명령은 그 글의 색인을 현재 본문과 실제 댓글로 교체합니다.

후속 질문은 최근 성공 대화 최대 3턴을 이용해 검색어를 재구성합니다. 저장되는 작업 기록은 실제 실행 단계, 상태, 결과, 소요 시간입니다. 로그인 전 대화 목록은 공동으로 표시됩니다. 2026-12-15에 실제 Chrome과 Gemini를 사용해 출처 있는 답변, 후속 질문, 근거 부족, 서버 재시작 뒤 대화·검색 질문·작업 기록 복원과 출처 링크를 표본 환경에서 확인했습니다. 전체 색인의 브라우저 검증은 프로젝트 루트에서 `$env:PYTHONPATH = (Get-Location).Path`를 설정한 뒤 `python tests/rag_browser_smoke.py --full-index`를 실행합니다.

OpenAI 전체 색인에서도 Chrome으로 `mini GPT 구현`의 답변 출처를 클릭해 게시글 34번 상세 화면이 열리는 것을 확인했습니다. 게시판 전체 작성자 순위 질문과 게시판과 무관한 질문에는 출처 없이 근거 부족 응답이 표시됐습니다.

## Day 4 · 로컬 MCP 도구

프로젝트 가상환경에 `requirements.txt`를 설치하고 PostgreSQL과 OpenAI D 색인을 준비합니다. MCP 클라이언트에서 stdio 실행 파일은 프로젝트의 `.venv/Scripts/python.exe`, 인수는 `-X`, `utf8`, `mcp_server.py`의 절대 경로로 설정합니다. 서버는 Flask와 같은 `.env`를 읽습니다.

| 도구 | 호출 인수 예시 | 결과 |
| --- | --- | --- |
| `search_posts` | `{"query":"mini GPT","mode":"keyword","limit":5}` | 글 ID, 제목, 태그, 날짜, 상세 경로를 반환합니다. `mode="semantic"`은 OpenAI D 색인을 사용해 글별 최고 청크의 유사도도 반환합니다. 두 모드에서 `tag`, `date_from`, `date_to`를 사용할 수 있습니다. 기간은 양 끝 날짜를 포함하며 수집 글은 원문 날짜, 나머지 글은 한국 시간 작성일을 기준으로 합니다. 검색은 기본 5건, 최대 20건입니다. |
| `get_post` | `{"post_id":34,"comment_limit":10}` | 본문, 원문 출처, 댓글을 조회합니다. 댓글은 기본 10개, 최대 50개이며 다음 페이지가 있으면 `next_comment_offset`을 `comment_offset`으로 전달합니다. |
| `suggest_tags` | `{"title":"작은 GPT 구현","body":"어텐션 구현 과정을 기록했습니다."}` | 기존 태그를 우선해 `existing_tags`와 `new_tags`를 합쳐 최대 5개 제안합니다. |

성공에는 `ok`, `call_id`, `data`가 들어갑니다. 실패에는 MCP의 `isError`와 `ok: false`, `call_id`, `error.code`, `error.message`가 들어갑니다. 검색 결과가 없으면 성공 응답에 빈 목록을 반환합니다. 대표 오류 코드는 `INVALID_INPUT`, `NOT_FOUND`, `UPSTREAM_ERROR`입니다.

호출 로그는 `ignore/mcp-calls.jsonl`에 시간, 호출 ID, 도구명, 성공 여부, 소요 시간, 결과 수, 오류 코드를 한 줄씩 기록합니다. 클라이언트가 받은 호출 ID로 로그를 찾을 수 있습니다.

```powershell
.\.venv\Scripts\python.exe -X utf8 tests/mcp_smoke.py
Get-Content -Tail 13 ignore/mcp-calls.jsonl
```

로컬 stdio 검증에서 도구 목록과 13회 호출을 확인했습니다. 키워드·기간·태그 필터, 의미 검색, 글 상세, 합성 초안 태그 추천, 입력 오류, 없는 글, API 키가 비어 있을 때의 외부 요청 오류를 검증했습니다. 의미 검색과 정상 태그 추천은 실제 OpenAI API를 사용했습니다.

## Day 5 · 게시판 Agent

스키마를 갱신하고 프런트엔드를 빌드한 다음 Flask를 실행합니다.

```powershell
.\.venv\Scripts\python.exe -X utf8 rag_index.py --init
npm run build
.\.venv\Scripts\python.exe -X utf8 app.py
```

`POST /api/agent/run`은 `question`, `title`, `body`, `post_id`를 작업에 맞게 받습니다. `intent`에 `board_qa`, `duplicate_check`, `writing_help`, `thread_summary`를 지정하거나 생략해 자동 분류를 사용합니다. Agent는 Day 4 MCP 서버와 동일한 호출 처리기와 입력 검증을 프로세스 내에서 사용합니다. 한 요청당 도구는 최대 4회 실행하며 동일한 도구와 입력의 반복을 차단합니다. 도구 실패는 최종 답변과 실행 기록에 표시됩니다.

**시연 순서**는 새 글 작성 → 초안 입력 → AI로 점검 → 중복 가능성·권고 행동·관련 글·제목·태그·사용 도구 확인 → 필요하면 제목·태그 적용 → 게시글 저장입니다. 관련 글은 새 탭에서 열립니다. 도구는 조회와 제안만 수행하며 마지막 저장 버튼을 누르면 게시글이 생성됩니다.

### 통합 검증

합성 글과 댓글을 넣은 임시 PostgreSQL에서 실제 Luna·임베딩·Chrome으로 검증합니다. 테스트 글과 대화는 임시 DB를 정리할 때 제거됩니다.

| 테스트 요청 | 확인 항목 |
| --- | --- |
| 오로라 관측 장치의 저장 간격 질문을 새 글로 올려도 될까? | 유사 글과 상세 조회, 제목·태그 및 게시 방식 제안, 사용 도구, 사용자가 직접 저장 |
| 오로라 관측 장치 초안의 제목과 태그를 추천해 줘 | 태그 추천 도구 호출과 제안 표시 |
| 오로라 관측 장치 글과 댓글을 요약해 줘 | 상세 조회와 댓글의 교정 카드 제안 요약 |
| 오로라 관측 장치는 몇 분마다 기록을 저장하나요? | 7분이라는 답과 근거 게시글 |
| 이번 주 토요일 달 표면 식당 예약 전화번호는? | 자동 분류와 근거 부족 응답 |

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -X utf8 tests/agent_smoke.py
```

검색된 후보의 점수는 중복 판정 확률이 아니다. 게시글 상세를 확인해 같은 주제와 같은 질문을 구별하고, 근거를 검증할 수 없으면 판단을 보류한다. 현재 검색은 색인된 글 범위에 한정되며 작성자 순위 같은 전수 집계는 별도 기능이 필요하다. 긴 글과 댓글은 생성 입력에서 일부만 사용하며, OpenAI 호출이 실패할 수 있다. 저장은 사용자가 결정하고, 로컬 게시판의 표시 이름과 대화에는 로그인 기반 사용자 구분이 적용되지 않는다.

---

## 11. 제출용 프로젝트 요약

### 프로젝트 소개

학습 포럼은 게시글과 댓글을 검색해 출처가 있는 답변을 제공하는 게시판입니다. 글을 올리기 전에는 Agent로 비슷한 질문을 확인하고 제목과 태그를 제안받을 수 있습니다.

### 사용 기술

| 영역 | 기술 |
| --- | --- |
| 웹 화면 | HTML, CSS, 바닐라 TypeScript, fetch |
| 서버와 저장소 | Flask, PostgreSQL 16, pgvector |
| 답변과 임베딩 | OpenAI Responses API의 `gpt-5.6-luna`, `text-embedding-3-small`, tiktoken |
| 도구와 검증 | Python MCP SDK의 stdio, Playwright와 Chrome |

### 실행 방법과 환경 변수

Python 3.10 이상, Node.js/npm, Docker Desktop을 준비합니다. 프로젝트 루트의 `.env`에 본인 OpenAI API 키를 설정한 다음, 빈 로컬 DB를 대상으로 PowerShell에서 실행합니다.

```powershell
docker compose up -d --wait
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe -X utf8 index_imported.py --seed
npm run build
.\.venv\Scripts\python.exe -X utf8 app.py
```

[로컬 게시판](http://127.0.0.1:5000/)을 엽니다. 브라우저 검증을 재현하려면 Chrome을 설치하고 `$env:PYTHONPATH = (Get-Location).Path`를 지정한 뒤 `.\.venv\Scripts\python.exe -X utf8 tests/seed_browser_smoke.py`를 실행합니다. 검증 계정에는 임시 DB 생성 권한이 필요합니다.

| 환경 변수 | 값 또는 용도 |
| --- | --- |
| `OPENAI_API_KEY` | 본인 API 키. 로컬 `.env`에 저장 |
| `DATABASE_URL` | 생략 시 Compose의 로컬 `board` DB |
| `OPENAI_LLM_MODEL`, `OPENAI_REASONING_EFFORT`, `OPENAI_MAX_OUTPUT_TOKENS` | `gpt-5.6-luna`, `low`, `1200` |
| `OPENAI_EMBEDDING_MODEL`, `OPENAI_EMBEDDING_DIMENSIONS` | `text-embedding-3-small`, `768` |
| `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP` | `1000`, `130` (토큰) |
| `RAG_CHUNK_TOP_K`, `RAG_POST_TOP_K` | 청크 `10`개, 게시글 최대 `5`개 |

### 웹 화면 설명

| 화면 | 할 수 있는 일 |
| --- | --- |
| 게시글 목록 | 제목·작성자·태그·날짜 확인, 검색, 태그 필터, 페이지 추가 |
| 게시글 상세 | 본문, 댓글, 수집 원문 링크 확인, 댓글 작성, AI 요약 |
| 게시글 작성 | 제목·본문·작성자·태그 입력, AI 점검과 제목·태그 적용, 저장 |
| AI 도우미 | 질문, 답변과 출처 링크 확인, 이전 대화와 작업 기록 열기 |
| 게시판 Agent | 도구 기반 게시판 질문과 사용 도구, 작업 기록 확인 |

### API 목록

| 메서드 | 경로 | 용도 |
| --- | --- | --- |
| GET | `/api/posts`, `/api/posts/<id>` | 목록과 상세 조회 |
| POST | `/api/posts`, `/api/posts/<id>/comments` | 게시글과 댓글 작성 |
| GET | `/api/rag/scope` | 현재 검색 가능한 게시글 범위 |
| GET | `/api/rag/chats`, `/api/rag/chats/<id>` | 이전 대화 목록과 상세 |
| POST | `/api/rag/ask` | 출처가 있는 답변 생성 |
| POST | `/api/agent/run` | 도구 실행과 최종 제안 |

### 데이터 구조

```mermaid
erDiagram
    POSTS ||--o{ COMMENTS : "포함"
    POSTS ||--o{ POST_TAGS : "연결"
    TAGS ||--o{ POST_TAGS : "연결"
    POSTS ||--o{ SEED_RECORDS : "시드 식별"
    POSTS ||--o| IMPORTED_POSTS : "원문 정보"
    POSTS ||--o{ RAG_OPENAI_CHUNKS : "청크 및 벡터"
    RAG_CHATS ||--o{ RAG_TURNS : "답변과 출처"
    AGENT_RUNS {
        bigint id PK
        text intent
        jsonb result
        timestamptz created_at
    }
```

### RAG 구현 방식

```mermaid
flowchart LR
    P["제목·태그·본문·댓글"] --> C["D 청킹과 임베딩"]
    C --> V["pgvector"]
    Q["질문"] --> F["후속 질문이면 검색어 재구성"]
    F --> S["Exact cosine 검색"]
    V --> S
    S --> K["청크 10개에서 게시글 최대 5개"]
    K --> L["Luna 구조화 답변"]
    L --> D{"인용 근거 확인"}
    D -->|충분| A["답변과 게시글 링크"]
    D -->|부족| B["근거 부족 응답"]
```

시드와 수집 게시글은 같은 색인기를 사용합니다. 본문과 댓글을 각각 청킹하고, 유효한 청크 ID에 연결된 제목과 링크를 서버가 붙입니다. 같은 시드 데이터를 다시 색인하면 기존 벡터와 청크 ID를 재사용합니다.

### MCP tool 목록

| 도구 | 역할 |
| --- | --- |
| `search_posts` | 키워드 또는 의미 검색. 태그와 기간 필터 지원 |
| `get_post` | 글 ID로 본문, 원문 링크, 댓글 조회 |
| `suggest_tags` | 제목과 본문에 맞는 태그를 최대 5개 제안 |

각 호출은 입력 검증을 거치고 오류 코드와 호출 ID를 반환합니다. 도구 이름, 처리 시간, 결과 수와 상태는 로컬 JSONL 로그에 남습니다.

### Agent 처리 흐름

```mermaid
flowchart LR
    U["사용자 요청"] --> I["질의응답·중복 확인·글쓰기 보조·댓글 요약 분류"]
    I --> T["MCP 도구 선택과 실행"]
    T --> R["결과와 실패 이유 확인"]
    R --> O["최종 제안·출처·도구 목록"]
    R --> G["실행 기록 저장"]
    O --> M["사용자가 검토 후 저장"]
```

한 요청에서 도구는 최대 4회 호출합니다. 같은 도구와 동일 입력의 반복은 차단하며, 실패 이유는 응답과 기록에 표시합니다.

### 통합 시나리오 실행 결과

별도의 합성 DB에서 새 글 초안을 입력하고 **AI로 점검**을 실행했습니다. Agent는 검색, 상세 조회, 태그 제안을 순서대로 호출했습니다. 기존 글이 같은 질문을 다뤄 중복 가능성을 **높음**으로 표시하고 기존 글에 댓글을 남기라고 제안했습니다. 추천 제목, 태그 3개, 관련 글 1번과 작업 기록을 화면에서 확인했습니다. 검증 중에는 제안을 적용한 뒤 저장 버튼을 눌러 새 글 상세로 이동했고, 점검 직후에는 DB의 글 수가 그대로 1개임을 확인했습니다.

![AI 점검에서 중복 가능성, 관련 글, 사용 도구와 작업 기록을 표시한 Chrome 화면](readme-assets/agent-draft-check.png)

빈 DB 재현 검증에서는 시드 글 30개와 멘토 댓글 30개를 색인해 768차원 벡터 60개를 저장했습니다. 재실행에서는 신규 임베딩이 0개였고 청크 ID 60개가 유지됐습니다. Chrome에서 문맥 교환의 정의를 정리하고 작은 예제로 확인하라는 멘토 댓글이 답변에 반영됐으며, 출처를 클릭해 2번 글 상세로 이동했습니다. 달 표면 식당 예약 번호 질문에는 근거 부족 문구가 표시됐고 출처 링크는 0개였습니다.

![문맥 교환 질문에 멘토 댓글을 근거로 답하고 글 2번 링크를 표시한 Chrome 화면](readme-assets/seed-rag-citation.png)

![달 표면 식당 예약 번호 질문에 근거 부족을 표시한 Chrome 화면](readme-assets/seed-rag-abstention.png)

### 테스트 질문 5개와 결과

2026-12-16 실제 OpenAI와 별도의 합성 DB에서 실행했습니다. 첫 네 건은 Chrome 화면, 마지막 질문은 같은 서버의 Agent API에서 확인했습니다. 글 번호는 임시 DB 기준입니다.

| 테스트 질문 또는 요청 | 실제 결과 | 도구와 출처 | 판정 |
| --- | --- | --- | --- |
| 합성 오로라 관측 장치가 몇 분마다 기록을 저장하는지 질문을 올려도 될까요? | 중복 가능성 높음. 기존 글에 댓글을 남기라고 제안했고 제목과 태그 3개를 표시했습니다. 사용자가 저장 버튼을 누른 뒤에 새 글이 생성됐습니다. | `search_posts`, `get_post`, `suggest_tags` · 글 #1 | 통과 |
| 기록 간격과 관측 로그를 다룬 초안의 제목과 태그를 추천해 줘. | ‘오로라 관측 장치의 기록 간격과 관측 로그 설계’를 제안했습니다. 태그는 관측 장치, 기록 간격, 가상 오로라였습니다. | `suggest_tags` | 통과 |
| 합성 오로라 관측 장치 게시글과 댓글을 요약해 줘. | 저장 주기는 7분이며 게시판 댓글은 파란색 교정 카드를 챙기라고 제안했다고 요약했습니다. 수집 원문의 댓글 여부도 별도로 표시했습니다. | `get_post` · 글 #1 | 통과 |
| 합성 오로라 관측 장치는 몇 분마다 기록을 저장하나요? | 7분마다 저장한다고 응답했고 근거 게시글 링크를 표시했습니다. | `search_posts`, `get_post` · 글 #1 | 통과 |
| 이번 주 토요일 달 표면 식당 예약 전화번호는? | 게시판 질문으로 자동 분류했고 답변할 근거가 부족하다고 응답했습니다. 채택된 출처는 0개였습니다. | `search_posts`, `get_post` | 통과 |

### 구현하며 배운 점

- 구조화된 답변에 청크 ID를 받으면 검색 후보와 대조해 출처를 검증할 수 있습니다. 게시글 제목과 URL은 DB 값을 사용하므로 화면의 출처 링크를 실제 상세 화면까지 확인할 수 있습니다.
- 검색 후보는 질문과 가까운 일부 글입니다. 특정 글의 댓글은 근거로 삼을 수 있지만, 작성자 순위는 전체 게시글을 대상으로 한 집계가 필요합니다.
- 도구 실패를 오류 코드와 호출 ID로 반환하면 사용자에게 실패 이유를 설명하면서 같은 호출을 로그에서 찾을 수 있습니다.
- 본문과 댓글을 별도로 청킹하고 입력이 같은 벡터를 재사용하면 추가 댓글을 반영할 때 임베딩 비용을 줄일 수 있습니다.

### 한계점과 개선 아이디어

- 새 글과 댓글의 검색 반영에는 현재 색인 명령이 필요합니다. 변경된 글을 작업 큐에 넣으면 운영 중 자동으로 갱신할 수 있습니다.
- 게시판 순위처럼 전체를 집계하는 질문에는 별도의 집계 도구가 필요합니다. 한국어 용어 검색 품질은 평가 질문을 늘려 비교할 수 있습니다.
- 실제 원문 댓글이 수집되지 않은 글은 요약 근거가 원문 본문과 게시판에 입력된 댓글로 제한됩니다.
- 로그인 없는 데모 환경에서는 이전 대화 목록이 공유됩니다. 사용자별 이력을 제공하려면 세션 소유권과 접근 권한을 추가해야 합니다.
