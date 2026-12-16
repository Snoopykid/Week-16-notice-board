# 정글 학습 게시판 도우미

정글 13기 [16주차 개인 과제](https://jungle-lms.krafton.com/learning/1338) · [4분 발표 대본](docs/demo.md) · [로컬 실행](#로컬-실행) · [비교 실험 재현](#재현-명령)

## 이 질문, 이미 누군가 올렸을까?

<p align="center">
  <a href="docs/screens/draft.png"><img src="docs/screens/draft.png" width="71.43%" alt="스레드 전환 비용에 관한 질문을 작성하고 글쓰기 도우미에서 AI로 초안 점검을 선택하는 화면"></a>
</p>

글쓰기 화면에서 **AI로 초안 점검**을 누르면 기존 글과 질문의 초점을 비교해 새 글을 쓸지, 댓글로 이어갈지 제안한다. 작성자는 근거가 된 글을 열어 보고 필요한 제안만 적용한다.

| 게시글 67편 | 검색용 조각 490개 | MCP 도구 4개 |
| --- | --- | --- |
| 학습 시드 32편 · 포럼 32편 · 직접 작성 3편 | 각 조각에 원문 ID와 벡터 저장 | Agent가 요청 유형 6가지에 맞춰 조합 |

*2026년 12월 16일 개발 DB 기준. 저장소의 기본 시드는 32편이다.*

## RAG · 게시판을 검색하면 답이 어떻게 달라질까?

**저장할 때**　제목·본문·태그·댓글 → 최대 300자씩 분할 → 각 조각을 벡터로 변환해 MongoDB에 저장

**질문할 때**　질문을 벡터로 변환 → 코사인 유사도 상위 3개 조각 검색 → Gemini가 원문을 참고해 답변

> “게시판 3주차 BFS와 DFS 개념 글의 예시에서 두 탐색의 정점 방문 순서를 각각 알려줘.”

같은 모델과 질문, 지시문, 온도 0을 사용하고 참고 자료만 바꿨다.

<p align="center">
  <a href="docs/screens/rag.png"><img src="docs/screens/rag.png" width="71.43%" alt="검색 자료가 없으면 모른다고 답했고, 청크 3개를 주면 BFS는 ABCD, DFS는 ABDC 순서로 원문과 일치했다"></a>
</p>

<details>
<summary>실험 결과와 해석 범위</summary>

| 조건 | 관찰 |
| --- | --- |
| 검색 자료 없음 | “모른다.” |
| 상위 3개 청크 제공 | BFS는 A → B → C → D, 재귀 DFS는 A → B → D → C. 원문과 일치했다. |

원문에 근거하라는 조건에서 구체적인 예시를 재현한 단일 실험이다. 전체 질문의 정확도 개선 폭은 측정하지 않았다.

</details>

## 같은 글을 읽는데 왜 MCP를 쓸까?

<p align="center">
  <a href="docs/screens/mcp.png"><img src="docs/screens/mcp.png" width="71.43%" alt="API 직접 호출은 연결이 간단하지만 앱별로 연동 코드를 관리한다. MCP는 서버와 연결 관리가 추가되지만 여러 클라이언트가 도구를 공유할 수 있다."></a>
</p>

두 방식으로 3주차 글을 조회한 결과 **본문과 댓글까지 일치했다.** 게시판 API 주소가 바뀌어도 `get_post`의 사용법이 같으면 MCP 서버에서만 주소를 고치면 된다.

<details>
<summary>실제 요청 주소와 도구 입력 비교</summary>

| 비교 항목 | Flask API 직접 호출 | MCP 도구 호출 |
| --- | --- | --- |
| 클라이언트가 사용하는 정보 | HTTP 메서드와 URL | 연결 후 `list_tools()`로 확인한 도구 이름과 입력 형식 |
| 같은 글 조회 | `GET /api/posts/jungle13-concept-03` | `get_post(post_id="jungle13-concept-03")` |
| 실제 반환값 | 3주차 BFS·DFS 글 | 본문과 댓글을 포함한 전체 JSON 일치 ✅ |

</details>

## Agent 통합 시연 결과 · 제목이 비슷하면 중복일까?

<p align="center">
  <a href="docs/screens/agent.png"><img src="docs/screens/agent.png" width="71.43%" alt="관련 글 검색 후 세 편의 본문과 댓글을 비교하고 새 질문에 쓸 태그를 추천하는 과정"></a>
</p>

**“스레드 전환 비용은 왜 발생하나요?”**라는 제목의 글은 본문에서 스레드의 정의를 묻고 있었다. 초안은 문맥 교환 비용이 발생하는 이유를 묻기 때문에 Agent가 새 글 작성을 제안했다.

<details>
<summary>참고 글 3편과 추천 제목·태그 확인</summary>

| 확인 항목 | 개발 DB에서 실행한 결과 |
| --- | --- |
| 중복 판단 | 관련 글 있음. 비슷한 제목의 글은 스레드의 정의를 묻고 초안은 전환 비용을 묻는다. |
| 참고 글 | 스레드 전환 비용은 왜 발생하나요?, 7주차 Pintos 과제 글, 7주차 우선순위 역전 개념 글 |
| 권장 행동 | 질문의 초점이 달라 새 글로 게시하라고 제안 |
| 추천 제목 | 프로세스와 스레드 학습 중 문맥 교환(Context Switching) 비용이 헷갈립니다 |
| 추천 태그 | 프로세스, 스레드, 문맥 교환, 운영체제, CS |
| 작성자 확인 | 브라우저에서 초안 보존과 제목 적용·복원을 확인했다. 저장 검증은 별도 임시 DB에서 수행했다. |

</details>

## 왜 8~9월 리포트에 11월 글이 나왔을까?

11월에 쓴 글의 **본문에 9월 링크**가 있었다. 검색 결과만 보고 기간을 판단하면 이런 글까지 섞인다.

- **수정** · 기간별 빈도 질문은 `get_board_activity`로 처리한다. 한국 시간 기준으로 학습 시드는 학습 기준일, 나머지 글은 작성일로 먼저 걸러낸다.

<p align="center">
  <a href="docs/screens/report.png"><img src="docs/screens/report.png" width="71.43%" alt="2026년 8~9월에 해당하는 글 15편과 태그별 글 수를 함께 보여주는 게시판 리포트"></a>
</p>

- **확인** · 2026년 8~9월에 해당하는 15편을 집계했다. 같은 글에서 같은 태그는 한 번만 세었고, BFS와 DFS는 각각 2편에 등장했다.
- **한계** · 태그가 없는 글은 글 수에는 포함되지만 주제별 빈도에는 반영되지 않는다.

---

## 기능별 사용 안내

| 사용자가 하려는 일 | 화면 | 결과 |
| --- | --- | --- |
| 학습 자료에서 답 찾기 | 학습 게시판·포럼 → 게시판에 질문 | 답변과 참고 글, 출처 ID, 실행 내역 |
| 특정 기간의 주제 파악 | 게시판 리포트 → 날짜 선택 | 글 수, 태그별 글 수, 해당 기간의 글 전체 |
| 질문을 올려도 될지 판단 | 글쓰기 → AI로 초안 점검 | 중복 판단, 새 글·댓글 제안, 추천 제목과 태그 |
| 긴 글이나 댓글 읽기 | 글 상세 | 본문 요약, 댓글 요약, 운영 검토 의견 |

## 시스템 구조

```mermaid
flowchart TD
  UI["브라우저 · 목록 / 상세 / 글쓰기"] -->|fetch| F["Flask · app.py"]
  F -->|글과 댓글 저장·조회| P[("MongoDB · posts")]
  F -->|저장 후 색인| I["index_chunks.py"]
  I -->|원문 읽기| P
  I -->|청크 임베딩| E["Gemini Embedding 2"]
  I -->|원문과 벡터 저장| C[("MongoDB · rag_chunks")]
  F -->|일반 질문| R["rag.py · 유사도 계산"]
  R -->|질문 임베딩| E
  R -->|벡터 읽기| C
  F -->|질문과 근거 또는 요약 자료| G["Gemini 3.5 Flash-Lite"]
  F -->|초안 점검 등| A["agent.py · 요청 분류 및 실행"]
  A -->|stdio| M["mcp_server.py · MCP 도구 4종"]
  M -->|검색·상세·추천·집계 API| F
  A -->|판단과 제안| G
```

- **화면** · HTML, CSS, JavaScript 모듈, Fetch API
- **서버** · Python 3.11 이상 필요(3.14에서 검증), Flask, PyMongo, python-dotenv
- **저장소** · Docker의 MongoDB 8.0. Python에서 직접 코사인 유사도를 계산한다.
- **AI** · Google Gen AI SDK, MCP Python SDK의 FastMCP와 ClientSession. API 키는 서버에서만 읽는다.

## 로컬 실행

프로젝트 루트에서 PowerShell로 실행한다. 기존 MongoDB 컨테이너를 쓰는 경우 아래의 ‘다시 실행’으로 이동한다. Docker Desktop이 켜져 있고 컨테이너와 가상환경이 모두 없는 경우에만 다음 명령으로 만든다.

```powershell
docker run -d --name jungle16-mongo -p 127.0.0.1:27017:27017 -v jungle16-mongo-data:/data/db mongo:8.0
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

프로젝트 루트의 `.env`에 `GEMINI_API_KEY=발급받은_키`를 한 줄로 넣는다. `.env`는 Git에서 제외된다. 아래 적재 명령은 빈 `jungle.posts`에서 처음 한 번 실행한다.

```powershell
docker cp .\seed\jungle13_posts.json jungle16-mongo:/tmp/jungle13_posts.json
docker exec jungle16-mongo mongoimport --db jungle --collection posts --file /tmp/jungle13_posts.json --jsonArray
$python = '.\.venv\Scripts\python.exe'
$seedPosts = Get-Content -LiteralPath '.\seed\jungle13_posts.json' -Raw -Encoding utf8 | ConvertFrom-Json
foreach ($post in $seedPosts) {
    & $python .\index_chunks.py $post.id
    if ($LASTEXITCODE -ne 0) { throw "색인 중단 $($post.id)" }
}
& $python -m flask --app app run
```

기본 접속 주소는 [게시판 목록](http://127.0.0.1:5000/static/index.html)이다. 다른 포트로 실행하려면 같은 터미널에서 `JUNGLE_FLASK_URL`을 해당 주소로 설정한 뒤 Flask를 시작한다. Agent의 MCP 도구도 이 주소로 Flask API에 요청한다. 예를 들어 `$env:JUNGLE_FLASK_URL = 'http://127.0.0.1:5001'`을 설정하고 `& $python -m flask --app app run --port 5001`을 실행한다.

### 다시 실행

```powershell
docker start jungle16-mongo
.\.venv\Scripts\python.exe -m flask --app app run
```

- 브라우저에서 `/static/index.html`을 연다. 루트 `/`에는 페이지가 없다.
- 초기 색인이 중단되면 시드 가져오기를 반복하지 말고 위의 PowerShell에서 `$python` 설정부터 다시 실행한다.
- 글과 댓글은 저장 후 Gemini에 검색용 텍스트를 보내므로 공개 가능한 학습 자료로 시연한다. API 한도와 비용이 적용될 수 있다.
- 글 저장이 성공했지만 색인 갱신이 실패하면 같은 글을 다시 올릴 필요가 없다. 상세 주소의 `id=` 뒤 값을 사용해 복구한다.

```powershell
$postId = Read-Host '다시 색인할 글 ID'
.\.venv\Scripts\python.exe index_chunks.py $postId
```

## API 목록

| Method | 경로 | 동작 |
| --- | --- | --- |
| GET | `/api/posts` | 학습 목록. `?source=forum`은 포럼 목록 |
| GET | `/api/posts/<id>` | 본문·댓글·출처 조회 |
| POST | `/api/posts` | 제목·본문·태그로 글 저장, ID와 색인 결과 반환 |
| POST | `/api/posts/<id>/comments` | 댓글 추가, 갱신된 검색 색인 상태 반환 |
| POST | `/api/posts/<id>/summary` | 제목과 본문을 요지·항목으로 요약 |
| GET | `/api/posts/search` | 필수 검색어 q, 선택 조건 tag·start·end |
| GET | `/api/posts/activity` | start~end 기간의 전체 글 및 상위 태그 집계 |
| POST | `/api/posts/suggest-tags` | 제목·본문으로 태그 최대 5개 추천 |
| POST | `/api/rag/ask` | question을 검색하고 답변·출처·실행 단계 반환 |
| POST | `/api/agent/check-draft` | title과 body로 중복 확인 및 개선 제안 |
| POST | `/api/agent/run` | 요청 유형과 입력에 따라 Agent 실행. 유형 생략 시 request를 분류 |

## 데이터와 RAG

| 컬렉션 | 저장 단위 | 주요 필드 |
| --- | --- | --- |
| `jungle.posts` | 게시글 한 편 | id, title, body, author, tags, created_at, comments 배열(author, body, created_at) |
| `jungle.rag_chunks` | 검색 조각 한 개 | _id(글 ID와 조각 번호), post_id, title, chunk_index, text, embedding_model, embedding |

[시드 파일](seed/jungle13_posts.json)에는 과제 요약 16편과 개념 설명 16편이 있다. 원자료의 링크는 sources에 남겼다. 개발 DB에는 별도로 수집한 포럼 원문 32편도 있다. 포럼 원문은 저장소에 포함하지 않아 새 환경에서는 포럼 목록이 비며 검색 순위와 리포트가 달라질 수 있다.

1. **색인** · 제목·본문·태그·댓글을 모아 최대 300자씩 나눈다. 긴 문단은 문장 경계, 공백, 글자 수 순으로 나눈다. 검색용 청크 앞에 제목을 붙여 임베딩한다.
2. **갱신** · 글·댓글을 저장한 뒤 같은 글만 다시 읽는다. 같은 위치의 제목·내용·모델이 같으면 기존 벡터를 재사용한다. 벡터 준비 후 변경분을 저장하고 남는 조각을 정리한다.
3. **검색** · 질문을 같은 모델로 임베딩한다. 코사인 유사도가 높은 청크 3개까지 선택한다. 같은 글에서 여러 조각이 나올 수 있다.
4. **응답** · 질문, 청크 원문, 글 ID와 제목을 Gemini에 보낸다. 응답의 출처 ID를 검색 후보와 대조해 중복을 제거한다. 유효한 출처나 답이 없으면 근거 부족을 안내한다.
5. **확인** · 목록 위의 제목을 누르면 원문이 열린다. ‘출처 정보’에서 ID를, ‘실행 내역’에서 실제 비교 개수와 선택 개수를 확인한다.

### 리포트 날짜 기준

시드의 실제 생성일은 `created_at`에 보존한다. 목록·상세와 기간 리포트에는 별도 `learning_at`을 사용한다. 1~15주차 과제와 개념 글은 수집한 13기 포럼의 해당 주차 첫 등록일과 마지막 등록일을 각각 참고했다. 묶인 주차는 원래 범위를 유지했다. 16주차는 게시판 과제를 시작한 12월 10일을 사용했다. 이 날짜는 학습 시기를 보여 주기 위한 기준일이며 공식 발제일과 다를 수 있다.

포럼 원문과 직접 작성한 글은 작성일로 집계한다. 포럼에 월·일만 표시된 경우 한국 시간 정오로 저장했다.

## MCP와 Agent

| MCP 도구 | 용도 |
| --- | --- |
| `search_posts` | 유사 글 검색. 태그·시작일·종료일 선택 가능 |
| `get_post` | 글 ID로 본문과 댓글 조회 |
| `suggest_tags` | 제목·본문으로 태그 추천 |
| `get_board_activity` | 기간 내 전체 글과 주제 태그 상위 5개 집계 |

| 요청 유형 | 처리 결과 |
| --- | --- |
| 게시판 질문 | 글을 검색하고 상세 내용을 읽어 답변과 참고 링크 제공 |
| 중복 글 확인 | 초안과 유사 글을 비교하고 제목·태그와 다음 행동 제안 |
| 글쓰기 도움 | 초안을 바탕으로 제목·구성·태그 제안 |
| 댓글 요약 | 지정한 글의 댓글 요지와 남은 질문 정리 |
| 운영 검토 | 지정한 글의 댓글에서 검토가 필요한 표현 표시 |
| 주간 리포트 | 한국 시간 기준 기간 내 글 수와 많이 사용한 주제 태그 표시 |

### Agent의 판단과 호출 제한

- 전용 버튼은 요청 유형을 지정한다. 유형을 생략한 자유 요청은 Gemini가 분류한다. 주간·월간 주제 집계는 지원하는 날짜 표현을 먼저 판별해 리포트로 보낸다.
- Python이 유형별로 도구 순서를 결정한다. MCP는 표준 입출력으로 Flask API를 호출할 수 있게 연결한다. 실제 HTTP 요청은 MCP 서버가 보낸다.
- 요청마다 도구를 최대 5회 호출한다. 같은 도구와 같은 인자 조합은 다시 호출하지 않는다. 글 ID가 다르면 상세 조회를 반복할 수 있다.
- 화면의 실행 내역에 호출 순서와 결과를 표시한다. 오류가 있으면 실패 이유와 문의용 실행 번호를 확인한다. `logs/agent-runs.jsonl`에 시각·실행 ID·유형·단계·오류 수를 남긴다. 로그와 .env는 Git에서 제외한다.
- 일반 질문은 Flask가 직접 청크를 검색한다. ‘관련 글의 본문과 댓글까지 읽고 답변’을 켜면 Agent가 MCP로 검색과 상세 조회를 수행한다.

## 초안 점검 호출 순서

```mermaid
sequenceDiagram
  actor U as 작성자
  participant B as 글쓰기 화면
  participant A as Flask와 Agent
  participant M as MCP 서버
  participant G as Gemini
  U->>B: 제목과 본문 입력 후 AI로 초안 점검
  B->>A: POST /api/agent/check-draft
  A->>M: search_posts
  M-->>A: 유사 글 ID와 제목
  loop 후보 글 최대 3편
    A->>M: get_post
    M-->>A: 본문과 댓글
  end
  A->>G: 초안과 기존 글 비교
  G-->>A: 판단 근거와 추천 제목
  A->>M: suggest_tags
  M-->>A: 추천 태그
  A-->>B: 제안과 관련 글, 도구 실행 내역
  U->>B: 필요한 제안만 적용하고 저장
  B->>A: POST /api/posts
  A-->>B: 게시글 ID와 색인 결과
```

## 테스트 질문과 결과

2026년 12월 16일 개발 DB에서 실행했다. 응답은 핵심 내용만 발췌했다. 포럼 글과 직접 작성한 글의 유무, 모델 응답에 따라 결과가 달라질 수 있다.

| 질문 | 실제 답변 요지 | 확인한 근거 |
| --- | --- | --- |
| 미로에서 한 칸의 이동 비용이 모두 같을 때 최소 이동 횟수를 구하려면 어떤 알고리즘을 써야 하나요? | 너비 우선 탐색(BFS) | 3주차 개념 글과 포럼의 BFS·DFS 글 |
| Pintos에서 SPT는 어떤 역할을 하나요? | 아직 프레임이 없는 유효한 페이지도 추적한다. | jungle13-concept-09 |
| mov 명령으로 데이터를 옮길 때 접미사별 크기는 어떻게 되나요? | b, w, l, q 순서로 1, 2, 4, 8바이트 | 포럼 jungle-forum-d47d478e1a6c2e50 |
| 정글 13기 17주차 프로젝트 최종 심사의 항목별 배점은 어떻게 되나요? | 게시판에서 답할 근거를 충분히 찾지 못했어요. | 출처 0건 |
| 8월~9월 사이 많이 나온 주제를 알려줘 | 2026년 8~9월 15편. BFS·DFS·Flask·Jinja2·SSR 각 2편 | get_board_activity로 기간 집계 |

### 재현 명령

Flask와 MongoDB를 켜고 프로젝트 폴더의 **별도 VS Code PowerShell 터미널**에서 실행한다. 기본 포트는 5000이다. Flask를 5016에서 실행 중이라면 먼저 `$env:JUNGLE_FLASK_URL = 'http://127.0.0.1:5016'`을 입력한다.

```powershell
# MCP만 비교한다. Gemini 호출 없이 기존 글을 읽는다.
.\.venv\Scripts\python.exe compare.py --mcp-only
```

실제 출력 발췌

```text
직접 호출  GET /api/posts/jungle13-concept-03
MCP 호출   get_post(post_id=jungle13-concept-03)
JSON 전체 일치 (본문·댓글 포함) = True [3주차] 같은 그래프에서 BFS와 DFS는 왜 다른 길을 고를까?
```

같은 실행에서 도구 4개의 입력 형식을 조회하고 각 도구가 공백 입력을 거절하는지도 검사한다. 이 실험은 두 경로의 응답 일치 여부와 도구 탐색을 확인한다. 속도와 개발 시간은 측정하지 않았다.

```powershell
# MCP와 RAG 모두 비교한다. Gemini 키와 색인된 3주차 개념 글이 필요하다.
.\.venv\Scripts\python.exe compare.py

# 임시 DB와 모의 임베딩으로 저장·청킹·실패 복구·날짜·입력 검증
.\.venv\Scripts\python.exe verify_board.py
```

## 구현하며 배운 점

- **색인의 최신성** · 목록에서 읽히는 글도 색인에 없으면 검색되지 않았다. 저장과 색인 결과를 나눠 확인하고 댓글도 같은 글의 색인에 반영했다.
- **검색과 집계** · 8~9월 질문에 11월 글 본문의 9월 링크가 검색됐다. 주제 빈도는 기간으로 글을 먼저 제한하고 같은 글의 같은 태그를 한 번만 센다.
- **도구의 역할** · 글 제목만 보면 중복처럼 보여도 본문을 확인하면 질문의 초점이 달랐다. 검색으로 후보를 좁힌 후 상세 조회 결과를 판단에 사용했다.
- **오류 추적** · MCP 호출은 성공했지만 이후 모델 요청이 실패할 수 있었다. 중첩 예외에서 원인을 꺼내고 도구별 성공 기록과 최종 오류를 구분했다.

## 한계와 개선 아이디어

| 현재 한계 | 다음 개선 |
| --- | --- |
| 전체 벡터를 읽어 비교하므로 데이터가 늘면 비용이 증가한다. | 응답 시간과 검색 적중률을 기록하고 벡터 인덱스, 키워드 검색과 RRF를 비교한다. |
| 출처 ID가 유효해도 문장별 근거는 별도 확인이 필요하다. | 근거 문장과 원문 위치를 함께 표시한다. |
| 저장 요청에서 임베딩을 기다린다. 실패하면 수동 복구가 필요하며 잠금은 단일 Python 프로세스 범위다. | 작업 큐와 버전별 재시도, 색인 상태 추적을 추가한다. |
| 기간 표현은 정해진 패턴을 인식한다. 태그가 없으면 주제 빈도에 반영되지 않는다. | 모호한 날짜는 달력에서 확인하고 태그 표기를 표준화한다. |
| 학습용 로컬 앱으로 로그인과 작성자 권한 관리가 없다. | 외부 공개 전 인증·권한·호출량 제한을 추가한다. |
