# 개인 일정 관리 AI 웹앱

## 프로젝트 소개

목표와 마감일을 입력하고 안내문이나 메모를 추가하면, AI가 자료를 찾아 출처와 함께 답하거나 준비 계획을 제안합니다. 서버는 활동 시간과 기존 일정을 바탕으로 작업 시간을 배치합니다. 사용자는 주간 캘린더에서 계획을 검토하고 확정한 뒤, 완료한 구간을 표시하고 남은 작업을 재계획할 수 있습니다.

AI 게시판 도우미 과제의 게시글·댓글을 개인용 목표·메모로 적용했습니다. 예제 데이터는 목표 32개, 메모 20개, 일반 약속 20개, 참고 파일 4개를 제공합니다. RAG 검색과 Agent 실행 반복은 프로젝트 코드에서 구현했습니다.

## 사용 기술

| 영역 | 기술 |
| --- | --- |
| 화면 | React 19, JavaScript/JSX, Vite 8 |
| API와 저장소 | Python, Flask 3, psycopg 3, PostgreSQL 17, pgvector, Docker Compose |
| AI와 문서 처리 | OpenAI Python SDK, `gpt-6-luna`, `text-embedding-3-small`, MCP Python SDK(stdio), pypdf |

## 실행 방법과 환경 변수

Windows 11 26H2 환경에서 개발되었습니다.
현재는 아래의 실행 또한 Windows 환경만 지원합니다.

Python 3.11 이상, Node.js 20.19 이상(20.x) 또는 22.12 이상, Docker와 Compose가 필요합니다.

### 처음 한 번

```powershell
# powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Push-Location frontend
npm install
Pop-Location
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env`를 열고 `REPLACE_WITH_RANDOM_HEX`를 임의의 16진수 비밀번호로 바꿉니다.<br>
처음 DB를 띄울 때 그 비밀번호로 `calendar-db`볼륨 안에 DB 계정이 만들어집니다.<br>
**비밀번호를 임의로 변경한다면 기존의 DB에 접근하지 못할 수도 있습니다.**

`DATABASE_URL`은 Flask, MCP 서버, 마이그레이션·seed 명령에서도 읽습니다.<br>
AI 응답과 자료 색인을 사용하기 위해 `OPENAI_API_KEY`에 본인의 키를 설정하세요.

```dotenv
DATABASE_URL=postgresql://calendar:REPLACE_WITH_RANDOM_HEX@127.0.0.1:5432/calendar
OPENAI_API_KEY= USER_API_KEY
```

```powershell
docker compose up -d --wait
.venv\Scripts\python.exe -m backend.migrate
.venv\Scripts\python.exe -m backend.seed # 빈 DB에 예시 데이터 넣기
.venv\Scripts\python.exe -m backend.seed --attachments # 위의 예시 데이터와 참고 파일 연결하기.
```

예시(seed)데이터로 테스트하고 싶다면 `backend.seed`, `backend.seed --attachments` 옵션을 사용하세요.<br>

새로운 빈 캘린더를 사용하고 싶다면 생략하고, `migrate`만 사용하세요.

### 한 줄 실행

프로젝트 루트 경로에서
```powershell
.venv\Scripts\python.exe run.py
```

백엔드 서버의 상세 설정은 `config.toml`에서 구성할 수 있습니다.

| `config.toml` 항목 | 기본값 | 용도 |
| --- | --- | --- |
| `db.enabled` | `true` | Compose로 DB를 기동합니다. `false`면 가동 중인 DB를 사용합니다. |
| `db.stop_on_exit` | `false` | Compose로 기동한 DB를 종료 시 정지할지 지정합니다. |
| `backend.host` | `127.0.0.1` | Flask 호스트 |
| `backend.port` | `5000` | Flask 포트와 Vite 프록시 대상 포트 |
| `backend.python` | "" | 실행할 Python 경로. 비우면 프로젝트의 `.venv`를 사용합니다. |
| `frontend.host` | `localhost` | Vite 호스트 |
| `frontend.port` | `5173` | Vite 포트 |


수동 실행 때 Vite 프록시 대상을 바꾸려면 Vite를 띄우는 터미널에서 `API_TARGET`에 Flask URL을 설정합니다.

### 수동 실행

설치와 초기 DB 구성을 마친 뒤 프로젝트 루트에서 터미널 세 개를 사용합니다.

```powershell
# 터미널 1
docker compose up --wait -d
# 터미널 2
.venv\Scripts\python.exe -m flask --app backend.app:create_app run --host 127.0.0.1 --port 5000 --no-reload
# 터미널 3
Set-Location frontend
npm run dev
```

## 웹 화면 설명

### 캘린더 : 서울 시간 기준으로 일정을 등록하고 확인할 수 있습니다.
### AI 도우미 : 전체, 또는 선택한 목표에 대해 챗봇에게 질문할 수 있습니다.

![alt text](image.png)

---

### 목표 목록·상세 : 제목·본문·태그·마감을 관리합니다. AI 요약과 계획·재계획을 시작할 수 있습니다.

![alt text](image-1.png)

---

### 활동 시간 : 요일별 활동 시간대를 설정합니다. 목표별 설정이 없으면 기본 활동 시간을 사용합니다.

![alt text](image-2.png)
---
--- 

### 계획 초안 검토 : 작업·선후관계·준비 구간을 편집하고 부족 시간과 재계획 변경 내역을 확인합니다. 확정하면 작업과 일정이 캘린더에 반영됩니다. 
![alt text](image-3.png)
---
### 개발자 탭 : RAG 청킹 방식에 따라, 또는 RAG 유무에 따라 성능이 어떻게 변하는지 볼 수 있습니다.
![alt text](image-4.png)


## API 목록

경로의 `<uuid:…>`에는 해당 리소스의 UUID를 넣습니다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/api/goals` | 목표 목록 조회 |
| POST | `/api/goals` | 목표 생성 |
| GET | `/api/goals/<uuid:goal_id>` | 목표 상세와 작업·메모·자료·활동 시간 조회 |
| PATCH | `/api/goals/<uuid:goal_id>` | 목표 수정 |
| GET | `/api/goals/<uuid:goal_id>/deletion-preview` | 목표 삭제에 포함되는 데이터 확인 |
| DELETE | `/api/goals/<uuid:goal_id>` | 확인 후 목표와 종속 데이터 삭제 |
| POST | `/api/goals/<uuid:goal_id>/notes` | 추가 메모 등록 |
| PATCH | `/api/goals/<uuid:goal_id>/notes/<uuid:note_id>` | 추가 메모 수정 |
| DELETE | `/api/goals/<uuid:goal_id>/notes/<uuid:note_id>` | 추가 메모 삭제 |
| POST | `/api/goals/<uuid:goal_id>/files` | 참고 파일 한 개 업로드 |
| GET | `/api/goals/<uuid:goal_id>/files/<uuid:file_id>` | 첨부 정보와 색인 상태 조회 |
| GET | `/api/goals/<uuid:goal_id>/files/<uuid:file_id>/content` | 원본 파일 다운로드 |
| DELETE | `/api/goals/<uuid:goal_id>/files/<uuid:file_id>` | 첨부 파일 삭제 |
| POST | `/api/goals/<uuid:goal_id>/sources/<uuid:source_id>/retry` | 색인에 실패한 자료 재시도 |
| GET | `/api/events` | `from`과 `to` 사이의 기간과 겹치는 일정 목록 조회 |
| POST | `/api/events` | 일반 약속 생성. `source_message_id`로 약속 초안을 한 번만 저장 |
| GET | `/api/events/<uuid:event_id>` | 일정 상세 조회 |
| PATCH | `/api/events/<uuid:event_id>` | 일정 수정 |
| PATCH | `/api/events/<uuid:event_id>/completion` | 준비 구간의 완료 상태 변경 |
| DELETE | `/api/events/<uuid:event_id>` | 일정 삭제 |
| GET | `/api/availability` | 기본 활동 시간 조회 |
| PUT | `/api/availability` | 기본 활동 시간 설정 |
| PUT | `/api/goals/<uuid:goal_id>/availability` | 목표별 활동 시간 설정 |
| DELETE | `/api/goals/<uuid:goal_id>/availability` | 목표별 설정을 지우고 기본 활동 시간으로 복귀 |
| GET | `/api/conversations` | `goal_id` 또는 `scope=global` 범위의 대화 목록 조회 |
| POST | `/api/conversations` | 목표 또는 전체 범위 대화 생성 |
| GET | `/api/conversations/<uuid:conversation_id>/messages` | 대화 메시지 조회. `event_draft_saved_event_id`로 약속 초안의 저장 여부 확인 |
| DELETE | `/api/conversations/<uuid:conversation_id>` | 대화와 그 메시지·실행 기록 삭제. 저장한 일정과 계획 초안은 남김 |
| POST | `/api/agent/run` | 지정 유형 또는 `auto`로 AI 요청 실행. 응답의 `message`에 `event_draft_saved_event_id` 포함 |
| POST | `/api/rag/ask` | 같은 Agent를 `ask` 유형으로 실행 |
| GET | `/api/plan-proposals/<uuid:proposal_id>` | 계획 초안 조회 |
| PATCH | `/api/plan-proposals/<uuid:proposal_id>` | 초안 작업과 배치 편집 |
| POST | `/api/plan-proposals/<uuid:proposal_id>/commit` | 초안 확정 및 작업·일정 저장 |

## 데이터 구조

| 테이블 | 핵심 관계 |
| --- | --- |
| `goals`, `notes`, `files` | 목표 한 개에 메모와 참고 파일 여러 개를 연결합니다. 목표는 본문·태그·마감을, 파일은 서버 로컬 원본의 저장 키를 보관합니다. |
| `tasks`, `task_dependencies`, `events` | 목표의 준비 작업에 같은 목표 내 선행 작업을 연결합니다. 작업 하나를 여러 준비 구간으로 배치할 수 있으며 일반 약속의 목표·작업 ID는 비어 있습니다. |
| `availability_settings`, `availability_windows` | 기본 또는 목표별 설정에 요일별 활동 구간을 연결합니다. |
| `knowledge_sources`, `chunks` | 목표 본문·메모·파일을 각각 출처로 관리합니다. 출처에 속한 조각에는 텍스트, 페이지 번호, 버전, 벡터가 있습니다. |
| `conversations`, `messages` | 목표 또는 전체 범위의 대화에 요청·응답과 인용·사용 도구·경고, 약속 초안의 저장 일정 ID를 기록합니다. 메시지는 90일 동안 보관하고, 새 AI 요청 때 지난 메시지를 지웁니다. |
| `agent_runs`, `agent_steps` | 실행 이력에서 요청·응답 메시지를 참조하고 모델 및 도구 호출 단계의 소요 시간과 상태를 기록합니다. 질문 메시지가 지워지면 함께 지워집니다. |
| `plan_proposals` | 목표와 Agent 실행에 연결한 초안의 작업·배치·기준 버전·만료 시각을 저장합니다. |
| `file_deletions` | DB에서 연결을 제거한 로컬 원본을 정리하는 대기열입니다. |

## RAG 구현 방식

1. **색인.** 목표의 제목·본문·태그, 추가 메모, TXT·MD·텍스트 PDF를 검색에 사용합니다.<br>
텍스트는 최대 1,000자씩 자르고 이어지는 조각은 150자씩 겹칩니다. 끝부분 200자 안에 문단 경계가 있으면 그곳에서 자릅니다.<br>
PDF는 페이지마다 따로 분할해 페이지 번호를 보존합니다.

2. **임베딩과 저장.** `text-embedding-3-small`로 조각의 벡터를 생성해 PostgreSQL의 pgvector `vector(1536)` 컬럼에 저장합니다.

3. **검색.** 같은 모델로 질문을 임베딩한 뒤 현재 버전의 `ready` 조각만 비교합니다. 선택된 목표 대화에서는 해당 목표로 한정합니다. 검색 도구는 태그와 작성 시각 범위 필터도 받습니다.<br>
코사인 유사도 0.30 이상인 결과 중 높은 점수 순으로 최대 5개를 반환합니다.

4. **근거 판정.** 검색은 임계값 이상인 조각이 없으면 `evidence.sufficient=false`(`NO_RELEVANT_MATCHES`)를 반환합니다.<br>
Agent는 별도로 답변에 유효한 자료 인용 또는 일정 조회 결과가 있는지 확인하며, 근거가 부족하면 `INSUFFICIENT_EVIDENCE`를 표시합니다. 출처에는 목표 제목이나 파일명, PDF 페이지, 발췌가 포함됩니다.

5. **백그라운드 처리.** Flask 색인 워커가 처리 중인 자료를 읽고, 작업한 버전이 여전히 최신이면 조각을 교체해 `ready`로 바꿉니다. 추출이나 임베딩에 실패하면 사유와 함께 `failed`로 남깁니다.<br>
화면의 재시도 버튼이나 `.venv\Scripts\python.exe -m backend.rag_index --retry-failed`로 다시 처리할 수 있습니다. CLI에 `--goal-id <UUID>`를 붙이면 한 목표로 제한합니다.

## MCP tool 목록

| 도구 | 입력 | 출력과 용도 |
| --- | --- | --- |
| `search_knowledge` | `query`, 선택 `goal_id`·`tags`·`created_from`·`created_to` | 관련 조각·점수·인용, 조회할 수 없는 출처, 근거 유무를 반환합니다. 자료 질문과 계획 근거에 사용합니다. |
| `get_goal` | `goal_id` | 목표 상세, 준비 작업, 메모, 첨부·색인 상태, 활동 시간을 조회합니다. |
| `list_events` | `from`, `to`, 선택 `goal_id` | 요청 기간과 겹치는 일정 목록을 조회합니다. 질문에 답하거나 계획·약속의 충돌을 확인할 때 사용합니다. |
| `schedule_tasks` | `goal_id`, `mode`(`plan`/`replan`), `tasks`(작업 정보·예상 시간·선후관계·근거) | 배치 구간, 부족 시간, 변경 내역과 경고를 계산합니다. 실제 작업과 일정의 저장은 앱의 확정 API에서 처리합니다. |

도구는 성공 시 `{ok, data, error}`의 `data`에 결과를, 실패 시 `error`에 코드·메시지·상세 정보를 반환합니다.<br>
**Agent가 필요한 시점에 서버를 실행합니다.**<br>
별도 MCP 클라이언트에 연결하려면 프로젝트 루트를 작업 디렉터리로 지정하고 다음 명령을 stdio 서버로 등록합니다.

```powershell
.venv\Scripts\python.exe -m backend.mcp_server
```

## Agent 처리 흐름

```text
요청 및 대화 범위 확인 → 요청 유형 선택 → 모델이 도구 요청
→ 서버가 범위와 입력 검증 → stdio MCP 실행 → 결과를 모델에 전달
→ 추가 호출 또는 최종 응답 → 인용 검증 및 실행 이력 기록
```

- **분류와 실행 한도.** `auto`에서는 모델이 `ask`, `summarize`, `plan`, `replan`, `event` 중 하나를 선택합니다. 수정할 초안이 지정되면 그 초안의 계획 유형을 사용합니다.<br>
직접 구현한 반복은 분류를 포함해 모델 최대 6회, 실제 도구 실행 최대 8회, 요청 전체 90초로 제한합니다. 동일 도구·인자가 반복되면 이전 결과를 재사용하고 반복을 제한합니다.

- **도구 요건.** 질문 답변은 검증된 인용이나 성공한 일정 조회, 목표 요약은 `get_goal`과 검증된 인용이 필요합니다.<br>
새 계획과 재계획은 `get_goal`, `list_events`, `schedule_tasks`가 성공해야 하며 `search_knowledge`로 자료를 참고할 수 있습니다. 약속 초안은 `list_events`로 해당 시간 범위의 겹침을 확인합니다.

- **범위와 인용.** 서버는 도구 인자의 목표 ID를 대화 범위에 맞춰 강제합니다.<br>
계획·재계획과 일반 약속 등록의 일정 조회는 충돌 검사를 위해 전체 일정을 봅니다.<br>
응답과 작업의 구조화된 인용은 실제로 모델에 전달한 출처·조각만 채택하고, 응답 저장 전에 읽은 자료의 변경 여부도 확인합니다.

- **계획 제안에서 확정까지.** 모델이 작업·예상 시간·선후관계를 제안하면 서버가 마감 전 활동 시간에서 기존 일정과 충돌하지 않는 구간을 계산합니다.<br>
사용자가 초안 화면이나 대화에서 수정한 뒤 확정하면 서버가 버전·충돌·부족분 수락 여부를 재검사하고 한 트랜잭션으로 반영합니다.<br>
재계획은 완료 구간을 보존하고 남은 분량을 배치합니다.

## 통합 시나리오 실행 결과

5·6단계 검증에서 실제 모델과 브라우저로 다음 흐름을 확인했습니다.

1. 목표에 자료를 첨부하고 색인이 `ready`가 된 뒤, 질문과 요약에서 RAG 인용을 확인했습니다.
2. AI 계획이 MCP 도구 네 개를 사용해 초안을 만들었습니다. 검토 화면에서 편집과 작업 추가가 가능했고, 겹치는 구간을 제안에 저장할 때 `409 EVENT_CONFLICT`가 반환됐습니다.
3. 대화에서 초안을 수정하자 이전 초안이 `expired`가 됐습니다. 사용자가 확정한 뒤 작업과 일정이 저장됐고, 준비 구간 완료를 체크하자 목표의 진행률이 갱신됐습니다.
4. 재계획에서 완료 구간을 보존하고 미완료 분량만 다시 배치하는 것을 확인했습니다.

## 테스트 질문 5개와 결과

seed 목표 ‘알고리즘 발표 준비’를 복제하고 본문·태그·마감·메모 3개와 `algorithm-presentation-notice.md`를 포함한 검증용 목표의 대화에서 진행했습니다.

| 번호 | 질문 | 유형·실행 상태 | 사용 도구 | 시간 | 판정 |
| --- | --- | --- | --- | --- | --- |
| 1 | 발표 안내문에서 마감과 발표 조건을 찾아줘. | `ask` · `succeeded` | `search_knowledge` | 15.2초 | 통과 |
| 2 | 이 목표의 본문과 추가 메모를 요약해 줘. (AI 요약) | `summarize` · `succeeded` | `get_goal`, `search_knowledge` | 13.2초 | 통과 |
| 3 | 금요일 14시까지 발표 준비 일정을 잡아줘. | `plan` · `succeeded`, 초안 | `get_goal`, `list_events`, `search_knowledge`, `schedule_tasks` | 48.4초 | 통과 |
| 4 | 못 끝낸 슬라이드 작업을 반영해 남은 계획을 바꿔줘. | `replan`(`auto` 분류) · `succeeded`, 초안 | `get_goal`, `list_events`, `search_knowledge`, `schedule_tasks` | 38.8초 → 재실행 32.7초 | 통과 (첫 실행의 내부 ID 노출은 수정 후 재실행에서 해소) |
| 5 | 첨부하지 않은 행사 안내문에서 준비물을 찾아줘. | `ask` · `succeeded` → 재실행 `limited` | `search_knowledge` | 13.0초 → 재실행 15.0초 | 첫 실행 부분 통과, 수정 후 통과 |

1. **마감과 발표 조건.** 12/18(금) 13:00 PDF 제출, 14:00~16:00 발표, 발표 10분과 질의응답 5분, 슬라이드 8~12장 등의 조건을 안내문 조각 2개와 함께 답했습니다.

2. **목표 요약.** 목표 본문, 안내문 요구사항과 메모 3개를 포함했습니다. 인용 5개를 표시하고 확인한 부분을 요약했다고 밝혔습니다.

3. **발표 준비 일정.** 9개 작업을 기존 일정과 겹치지 않는 12개 구간으로 배치했고 부족분은 없었습니다. 모델은 안내문의 발표 당일 프로젝터 점검 시각과 12/16 14:00으로 잡힌 배치가 다르다고 알렸습니다. 확정 후에 작업 9개와 일정 12개가 생성됐습니다.

4. **남은 계획 재조정.** 완료 작업 3개를 재배치 대상에서 제외하고 완료 구간 4개를 보존했습니다. 180분짜리 슬라이드 작업은 이미 완료된 30분을 빼고 150분만 배치했습니다. 교체 대상은 미완료 구간 8개였고, 답변 본문에 목표와 안내문의 내부 UUID가 노출됐습니다.

5. **첨부하지 않은 안내문.** 첨부된 발표 안내문을 질문의 행사 안내문으로 해석해 준비물을 인용과 함께 답했습니다. 실제 첨부를 인용했지만 질문에서 지정한 자료가 첨부되지 않았다는 점을 짚지 않았습니다. 12월 12일에 같은 질문을 했을 때는 `limited`와 `INSUFFICIENT_EVIDENCE`가 반환됐습니다.

**수정 후 재실행.** 답변의 UUID 차단, 없는 자료 질문 지시, 회복된 도구 실패 경고 제외, 약속 초안 중복 저장 방지를 반영한 뒤 같은 방식으로 4·5번을 다시 실행했습니다.

- 5번은 `limited`와 `INSUFFICIENT_EVIDENCE`로 "근거를 확인하지 못했다"고 답했고, 비슷한 첨부 자료를 대신 인용하지 않았습니다.
- 4번은 확정한 계획의 첫 작업을 완료 처리한 뒤 실행했습니다. 완료 구간 1개를 보존하고 미완료 구간 4개를 교체 대상으로 제안했습니다.
- 3·4번 답변 본문과 대화 기록의 assistant 메시지 전체에서 UUID가 0건이었습니다.

## 구현하며 배운 점

<!-- 사용자 작성 -->

- 

## 한계점과 개선 아이디어

| 관찰된 한계 | 개선 아이디어 |
| --- | --- |
| 실제 모델은 같은 질문에서도 다른 결과를 냅니다. 5번 첫 실행에서는 비슷한 첨부 자료를 질문이 지정한 자료로 해석했습니다. 지시를 보강한 뒤에는 근거 부족으로 답했지만, "그 자료는 첨부되어 있지 않다"고 명시하지는 않습니다. | 질문이 가리키는 자료명과 첨부 목록을 서버에서 대조해 없는 자료임을 답변 앞에 고정 문구로 붙이는 방법을 검토합니다. |
| 검색 전 범위에 코사인 점수 0.30을 동일하게 적용합니다. 임계값 통과만으로 질문의 모든 조건을 뒷받침하는지는 알 수 없습니다. | 근거가 있는 질문과 없는 질문을 함께 평가해 임계값과 상위 결과의 적합성을 조정합니다. |
| 답변 본문의 UUID는 서버에서 `[내부 ID]`로 치환합니다. 모델이 ID 대신 제목을 쓰도록 지시했지만, 치환은 형식 기반이라 UUID가 아닌 내부 값은 걸러 내지 못합니다. | 본문에 들어갈 수 있는 내부 값을 도구 결과에서 모아 대조하는 방식으로 넓힙니다. |
| 약속 초안 중복 저장은 메시지와 일정 연결(`event_draft_saved_event_id`)로 막습니다. 저장한 일정을 지워도 연결을 유지하므로 같은 초안을 다시 저장할 수 없습니다. | 필요하면 삭제된 일정의 초안을 다시 저장하는 흐름을 별도로 둡니다. |
| 계획 초안은 생성 30분 뒤 만료됩니다. 로컬 단일 사용을 전제로 하며 첨부 원본도 실행한 PC에 저장됩니다. | 장시간 검토 뒤 입력을 복구하는 흐름과 로컬 원본 백업이 필요합니다. 여러 사용자를 지원하려면 인증과 데이터 분리가 필요합니다. |

## API 직접 호출 예

기본 설정에서 실행 중인 서버의 목표 첫 페이지를 조회합니다.

```powershell
curl.exe --fail-with-body -sS "http://127.0.0.1:5000/api/goals?limit=5&offset=0"
```

## 번외 : 랜딩 페이지

`landing/`은 앱을 소개하는 정적 페이지로, 앱 서버나 DB 없이 열립니다. 페이지 스크립트가 ES 모듈이라 `file://`로 열면 애니메이션과 다이어그램이 동작하지 않으므로 로컬 서버로 열어야 합니다.

```powershell
python -m http.server 8765 --bind 127.0.0.1 --directory landing
```

브라우저에서 http://127.0.0.1:8765/ 를 열고, 종료할 때는 Ctrl+C를 누릅니다.
