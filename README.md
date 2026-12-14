# 학습 포럼 — Day 1

Flask, PostgreSQL, 바닐라 TypeScript와 fetch로 만드는 학습 게시판입니다. AI 요약과 대화는 준비 중이며, pgvector를 이용한 RAG는 이후 일차에 구현합니다.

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

게시판 목록에서 제목·본문·작성자 검색, 태그 필터와 20개 단위 더 보기를 사용할 수 있습니다. 목록 끝에서 아래 휠을 2회 시도해도 다음 글이 표시됩니다. 글 작성과 상세·댓글 화면을 제공합니다. 작성자는 인증되지 않은 표시 이름이며 대화와 AI 요약 버튼은 준비 중입니다.

| Method | 경로 | 기능 |
| --- | --- | --- |
| GET | `/api/posts?page=1&q=검색어&tag=태그` | 게시글 목록 |
| GET | `/api/posts/<id>` | 게시글과 댓글 |
| POST | `/api/posts` | 글 작성: title, body, author, tags 배열 |
| POST | `/api/posts/<id>/comments` | 댓글 작성: author, body |

자세한 과제 목표는 [과제 요약](docs/assignment-overview.md), 일차별 계획은 [Day 1 목표](docs/goals/day-1.md)를 참고하세요.

포럼 데이터 수집은 [URL 수집과 사이트별 본문 추출 안내](docs/scraper.md)를 참고하세요.

수집한 게시글의 가져오기 대상은 `python import_forum.py chrome-extension/forum_output/forum_bodies_final.json`으로 확인합니다. DB 백업 후 같은 명령에 `--apply`를 추가하면 대상 글을 가져오고 예시 시드를 교체합니다. 원문 댓글이 수집되지 않은 글은 상세 화면에 해당 상태를 표시합니다.

## 검증

DB가 실행 중이고 시드가 입력된 상태에서 `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`를 실행합니다. 설치된 Chrome을 사용하는 화면 점검은 `.\.venv\Scripts\python.exe -m tests.browser_smoke`로 실행합니다.

## 16주차 발표 내용

• 프로젝트 소개

• 사용 기술

• 실행 방법과 환경 변수

• 웹 화면 설명

• API 목록

• 데이터 구조

• RAG 구현 방식

• MCP tool 목록

• Agent 처리 흐름

• 통합 시나리오 실행 결과

• 테스트 질문 5개와 결과

• 구현하며 배운 점

• 한계점과 개선 아이디어
