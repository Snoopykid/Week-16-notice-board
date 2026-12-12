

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

### 2단계 실행 (문서 색인과 검색)

로컬 `.env`에 `OPENAI_API_KEY`를 설정하고 위 명령으로 Flask를 실행합니다. 실패한 자료를 일괄 재등록하면 실행 중인 Flask 워커가 색인합니다. 한 목표로 범위를 좁히려면 `--goal-id <UUID>`를 추가합니다.

```powershell
.venv\Scripts\python.exe -m backend.rag_index --retry-failed
```

### 테스트

```powershell
.venv\Scripts\python.exe -m unittest discover -s backend\tests -v   # DB가 켜져 있어야 함
cd frontend; npm test; npm run build
```

### 종료

- Flask·Vite 터미널에서 `Ctrl+C`, DB는 `docker compose stop`.
- `docker compose down -v`는 seed를 포함한 DB 데이터를 모두 지웁니다.
