

# 프로젝트 소개
LLM 활용 기술을 배우는 과제입니다. RAG, MCP, Agent가 실제 서비스 기능으로 어떻게 연결되는지 직접 구현해 보는 것입니다.

# 사용 기술
- Frontend : React 19, React DOM, JavaScript/JSX
- Server : Node.js, Vite 8
- Backend : Python, Flask 3, psycopg 3, python-dotenv
- DB : PostgreSQL 17, Docker compose, pgvector

# 실행 방법 

## 일정 관리 웹앱 실행

주간 캘린더, 목표 목록·상세·작성, 메모, 기본 활동 시간을 제공합니다. 아래 명령은 Windows PowerShell에서 프로젝트 루트를 기준으로 합니다. Docker Desktop, Python, Node.js가 필요합니다.

### 처음 한 번

```powershell
# 로컬 DB 접속 정보 생성 (.env가 없을 때만)
if (-not (Test-Path .env)) {
  python -c "from pathlib import Path; from secrets import token_hex; Path('.env').open('x').write('DATABASE_URL=postgresql://calendar:' + token_hex(24) + '@127.0.0.1:5432/calendar\n')"
}
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
cd frontend; npm install; cd ..
```

### 실행 (터미널 3개)

```powershell
# 1) DB 기동 → 마이그레이션 → 빈 DB일 때만 seed (데이터가 있으면 거부되는 것이 정상)
docker compose up -d --wait
.venv\Scripts\python.exe -m backend.migrate
.venv\Scripts\python.exe -m backend.seed

# 2) API 서버: http://127.0.0.1:5000
.venv\Scripts\python.exe -m flask --app backend.app:create_app run --host 127.0.0.1 --port 5000 --no-reload

# 3) 화면: http://localhost:5173 (/api는 5000으로 proxy)
cd frontend; npm run dev
```

브라우저에서 `http://localhost:5173`을 엽니다.

### 한 번에 실행 (run.py)

마이그레이션·seed를 마친 뒤에는 아래 한 줄로 DB, API, 화면을 함께 띄웁니다. Ctrl+C를 누르면 API와 화면이 함께 종료되고, 셋 중 하나가 죽어도 나머지가 닫힙니다.

```powershell
.venv\Scripts\python.exe run.py                       # config.toml 사용
.venv\Scripts\python.exe run.py --config my.toml      # 다른 설정 파일
```

`config.toml`에서 포트·호스트, Docker DB 사용 여부(`db.enabled`), 종료 시 DB 정지(`db.stop_on_exit`), Python 경로를 바꿉니다. 화면의 `/api` 프록시는 `backend` 포트를 자동으로 따라갑니다. 비밀값은 계속 `.env`에 둡니다.

### 2단계 실행 (문서 색인과 검색)

로컬 `.env`에 `OPENAI_API_KEY`를 설정하고 위 명령으로 Flask를 실행합니다. 실패한 자료를 일괄 재등록하면 실행 중인 Flask 워커가 색인합니다. 한 목표로 범위를 좁히려면 `--goal-id <UUID>`를 추가합니다.

```powershell
.venv\Scripts\python.exe -m backend.rag_index --retry-failed
```

### 3단계 실행 (MCP 도구)

의존성을 추가한 뒤 `.venv\Scripts\python.exe -m pip install -r backend\requirements.txt`를 다시 실행합니다.
MCP 클라이언트에서 프로젝트 루트를 작업 디렉터리로 지정하고 아래 명령을 stdio 서버로 실행합니다. 서버의 표준 출력은 MCP 메시지용입니다.

```powershell
.venv\Scripts\python.exe -m backend.mcp_server
```

별도 Inspector 없이 확인하려면 DB를 켜고 `.venv\Scripts\python.exe -m unittest backend.tests.test_phase3.PhaseThreeTests.test_stdio_four_tools_and_shared_http_shapes -v`를 실행합니다. 테스트는 격리 스키마와 가짜 임베딩을 사용합니다.

### 4단계 실행 (대화와 AI 요청)

`OPENAI_API_KEY`를 설정하고 마이그레이션을 적용한 뒤 Flask를 실행합니다. 아래 예시는 실제 `gpt-6-luna`로 전체 대화의 저장된 일정을 조회합니다.

```powershell
$conversation = Invoke-RestMethod http://127.0.0.1:5000/api/conversations -Method Post -ContentType 'application/json' -Body '{"goal_id":null}'
$body = @{ conversation_id = $conversation.id; type = 'auto'; message = '이번 주 일정이 있나요?' } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:5000/api/agent/run -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 8
```

목표 요약을 확인하려면 해당 목표 ID로 대화를 만들고 `type=summarize`를 사용합니다. `type=event`는 일반 약속 초안을 반환하며, 확인한 초안은 화면에서 저장합니다.

### 5단계 실행 (계획 제안과 확정)

아래 PowerShell 예시는 마감과 활동 시간이 설정돼 있고 아직 작업이 없는 목표에 계획을 요청합니다. `$goalId`에 검증에 사용할 목표 UUID를 넣으세요. 첫 블록에서 제안을 조회하고 일정을 검토한 뒤, 저장할 경우에만 두 번째 블록을 실행하세요.

```powershell
$api = 'http://127.0.0.1:5000/api'
$goalId = '<목표 UUID>'
@{ goal_id = $goalId } | ConvertTo-Json -Compress | curl.exe --fail-with-body -sS -H 'Content-Type: application/json' --data-binary '@-' "$api/conversations" | Set-Variable reply
$conversation = $reply | ConvertFrom-Json
$request = @{ conversation_id = $conversation.id; type = 'plan'; message = 'Create a preparation plan for this goal.' }
$result = $request | ConvertTo-Json -Compress | curl.exe --fail-with-body -sS -H 'Content-Type: application/json' --data-binary '@-' "$api/agent/run" | ConvertFrom-Json
if (-not $result.proposal_id) { throw "제안을 만들지 못했습니다. $($result.message.content)" }
$proposalUrl = "$api/plan-proposals/$($result.proposal_id)"
$draft = curl.exe --fail-with-body -sS $proposalUrl | ConvertFrom-Json
$draft | ConvertTo-Json -Depth 12
```

제안이 `partial`이면 `shortfalls`에서 부족한 작업과 시간을 확인하세요. 부족분을 수락하는 경우에만 다음 명령의 `accept_partial`을 `$true`로 바꾸세요.

```powershell
$commit = @{ goal_version = $draft.goal_version; confirm = $true; accept_partial = $false }
$commit | ConvertTo-Json -Compress | curl.exe --fail-with-body -sS -H 'Content-Type: application/json' --data-binary '@-' "$proposalUrl/commit"
```

저장된 미완료 작업의 제목, 예상 시간 또는 의존성을 바꾸려면 목표에서 AI 재계획을 요청한 뒤 제안 화면에서 수정하고 확정하세요. 완료한 구간은 유지되며, 일부를 이미 완료한 작업은 예상 시간과 의존성을 유지합니다.

### 테스트

```powershell
.venv\Scripts\python.exe -m unittest discover -s backend\tests -v   # DB가 켜져 있어야 함
cd frontend; npm test; npm run build
```

### 종료

- Flask·Vite 터미널에서 `Ctrl+C`, DB는 `docker compose stop`.
- `docker compose down -v`는 seed를 포함한 DB 데이터를 모두 지웁니다.

- 실행 방법과 환경 변수

- 웹 화면 설명

- API 목록

- 데이터 구조

- RAG 구현 방식

- MCP tool 목록

- Agent 처리 흐름

- 통합 시나리오 실행 결과

- 테스트 질문 5개와 결과

- 구현하며 배운 점

- 한계점과 개선 아이디어
