# 기능 구현 명세서

## 1. 기능과 목적

- **기능명:** 실행 로그 (`/logs`, 게시판 상단의 "실행 로그" 링크)
- **사용 상황:** 로컬에서 앱을 돌리는 개발자가 에이전트 실행(`/api/agent/run`)이 어떻게 진행됐는지, 어디서 실패하거나 느렸는지 브라우저에서 확인할 때.
- **목적:** 이미 MongoDB에 저장되는 실행 메타데이터(`agent_runs`, `agent_tool_calls`, `mcp_tool_calls`)를 DB 셸 없이 브라우저에서 보고, 실행별 도구 호출 흐름과 실패·재시도·지연 원인을 찾는다.

## 2. 입력과 결과

- **실행 조건:** `/logs` 페이지를 연다. 로컬 실행 환경에서만 열리며, 그 밖의 환경에서는 접근할 수 없다. 저장된 실행이 없으면 빈 목록 안내를 보인다.
- **입력:**
  - (선택) 상태 필터: ok / partial / timed_out
  - 실행 하나를 선택하면 그 실행의 `run_id`
- **결과:**
  - 실행 목록(최신순): 시작 시각, 모드, 의도, 상태, 총 소요 시간, 도구 호출 수, 실패 코드
  - 실행 상세: 도구 호출을 순서대로 표시하고 각 호출의 도구명, 성공·실패와 오류 코드, 재시도 여부(일시적 실패 뒤 다시 부른 호출을 기존 retry 필드 기준으로 "재시도"로 표시), 소요 시간
  - MCP 서버 측 호출 기록(`mcp_tool_calls`)을 같은 실행 아래에 함께 보여, 에이전트 측 기록과 서버 측 기록을 대조할 수 있게 한다.
  - 조회 전용이며 로그를 수정·삭제하지 않는다.

## 3. 동작 흐름

1. **요청:** 개발자가 게시판 상단의 "실행 로그" 링크로 `GET /logs`를 연다. 상태 필터는 `?status=ok|partial|timed_out`, 실행 상세는 `?run=<run_id>`로 요청한다. 서버가 화면을 그리며 JS는 쓰지 않는다.
2. **처리:**
   1. `request.remote_addr`가 루프백(`127.0.0.1`, `::1`)이 아니면 404로 응답한다.
   2. 목록: `agent_runs`를 `started_at` 내림차순으로 최근 100건까지 읽는다. `status`가 허용값이면 그 값으로 거른다. 허용값이 아닌 값은 필터 없이 처리하고 안내를 붙인다.
   3. 상세: `agent_tool_calls`를 `run_id`로 찾아 `order` 순으로, `mcp_tool_calls`를 `run_id`로 찾아 `started_at` 순으로 읽는다. 에이전트 호출 가운데 기존 `retry` 필드가 true인 호출을 "재시도 N회차"로 표시한다. N은 바로 앞에 이어진 `retry=true` 호출 수 + 1이다(현재 코드는 최대 1회 재시도). `mcp_tool_calls`에는 `retry` 필드가 없어 재시도를 표시하지 않는다.
   4. 읽기만 하며 수정·삭제 경로를 두지 않는다.
3. **응답:** 목록 표(시작 시각, 모드, 의도, 상태, 소요 시간, 도구 호출 수, 실패 코드)와 상태 필터를 보여준다. 실행을 고르면 같은 페이지 아래에 에이전트 측 호출 표(순서, 도구명, 게시글 ID, 성공·실패와 오류 코드, 재시도 표시, 소요 시간)와 MCP 서버 측 호출 표를 나란히 보여준다.

**표시 형식:** 소요 시간은 ms 정수(`1234 ms`), 시각은 서버 로컬 시간 `YYYY-MM-DD HH:MM:SS`, 성공·실패는 `ok`/`failed`, 오류 코드가 없으면 `-`. 안내 문구는 아래 표의 문구를 그대로 쓴다.

| 상황 | 기능 동작 | 사용자에게 보이는 결과 |
| --- | --- | --- |
| 정상 처리 | 최신 실행 목록과, 고른 실행의 에이전트·MCP 호출을 읽는다 | 목록 표와 상세 두 표, 재시도 호출에 "재시도 N회차" |
| 결과 없음 (저장된 실행 없음·필터 결과 없음) | 빈 목록으로 그린다 | "저장된 실행이 없습니다" 안내 |
| 상세의 도구 호출 없음 | 실행 정보만 보인다 | "기록된 도구 호출이 없습니다" (MCP 쪽도 따로 안내) |
| 없는 `run_id` | 목록은 그대로 그린다 | "해당 실행을 찾을 수 없습니다" 안내 |
| 허용하지 않는 상태 값 | 필터 없이 목록을 그린다 | "알 수 없는 상태 필터" 안내와 전체 목록 |
| 로컬이 아닌 접속 | DB를 읽지 않고 404를 돌려준다 | 일반 404 페이지 |
| DB 조회 실패 | 기존 `PyMongoError` 처리와 같은 오류를 돌려준다 | "저장소 요청에 실패했습니다" 안내 |

### 3-1. 변경 범위

- **수정·추가 파일:**
  - `app.py`: `GET /logs` 라우트와 루프백 확인
  - `templates/logs.html`(새 파일), `static/board.css`(표 스타일), `templates/board.html`("실행 로그" 링크)
  - `mongo_schema.py`: 조회용 인덱스(`agent_runs.started_at`, `agent_tool_calls.run_id+order`, `mcp_tool_calls.run_id+started_at`)
  - `README.md`, `tests/test_logs.py`(새 파일)
- **API·데이터 변경:** HTML 페이지 `GET /logs` 하나를 추가한다. JSON API는 없다. 기존 컬렉션의 필드는 그대로 두고, 위의 인덱스만 추가한다(멱등 생성). 쓰기 경로는 없다.
- **선택한 방식과 이유:**
  - Jinja로 서버에서 화면을 그린다. 조회 전용 표라 JS와 별도 API가 필요 없다.
  - 로컬 판정은 접속 주소가 루프백인지로 한다. 실행 명령이 이미 `--host 127.0.0.1`이라 설정을 늘릴 필요가 없다. 대안인 환경 변수 플래그는 고르지 않았다. 위험: 리버스 프록시 뒤에 두면 모든 요청이 루프백으로 보여 이 판정이 무력화된다(현재 로컬 데모 구조에서는 해당 없음).
  - 재시도는 기존 `retry` 필드로 판정한다. "바로 앞 호출과 도구·게시글이 같으면 재시도"로 세면 같은 글을 정상적으로 두 번 읽은 호출도 재시도로 잘못 표시되기 때문이다. 2절도 같은 기준으로 맞춰졌다.
  - 저장 필드에는 질문·초안·응답 원문이 없으므로 화면에도 원문이 나오지 않는다.

## 4. 완료 기준과 검증

자동화 테스트의 파일이나 함수와 기대 동작을 기록한다. 실제 호출과 모의 응답을 구분한다.

| 테스트 상황 | 확인 방법 | 테스트 위치 (파일::함수) | 실제/모의 | 기대 결과 | 검증 이유 |
| --- | --- | --- | --- | --- | --- |
| 게시판의 "실행 로그" 링크 | `GET /` HTML 확인 | tests/test_logs.py::test_board_has_logs_link | 실제 (테스트 DB) | `실행 로그`·`/logs` 링크 | 진입 링크 누락 |
| 루프백 접속 | `REMOTE_ADDR`을 `127.0.0.1`, `::1`로 `GET /logs` | tests/test_logs.py::test_loopback_can_open | 실제 (테스트 DB) | 200 HTML, 저장된 실행 표시 | 로컬 접속까지 막힘 |
| 로컬이 아닌 접속 | `REMOTE_ADDR`을 `10.0.0.5`, `192.168.0.2`, `2001:db8::1`로 목록·상세·필터 요청, `Collection` 읽기 메서드 호출 기록 | tests/test_logs.py::test_remote_access_is_404_without_db_read | 실제 (테스트 DB) | 404, 실행 정보 미노출, DB 읽기 0회 | 외부에서 로그 열람, 판정 전 DB 조회 |
| 조회 전용 | 루프백에서 `/logs`, `/logs?run=...`에 POST·PUT·PATCH·DELETE | tests/test_logs.py::test_write_methods_are_rejected | 실제 (테스트 DB) | 405, `agent_runs`·`agent_tool_calls` 문서 그대로 | 로그 수정·삭제 경로 존재 |
| 정상 처리: 목록 최신순·100건 | 실행 101건을 무작위 순서로 저장 후 `GET /logs` | tests/test_logs.py::test_list_is_newest_first_and_limited_to_100 | 실제 (테스트 DB) | 최신 100건이 `started_at` 내림차순, 가장 오래된 1건 없음 | 정렬·개수 제한 누락 |
| 목록 표시 형식 | 실패 코드가 있는 실행과 없는 실행 저장 후 `GET /logs`, 행별 칸 확인 | tests/test_logs.py::test_list_formats_fields | 실제 (테스트 DB) | 시작 시각이 서버 로컬 `YYYY-MM-DD HH:MM:SS`, 모드·의도·상태(`partial`/`ok`), `1234 ms`, 도구 호출 수, 실패 코드, 실패 코드가 없으면 `-` | 시간대·단위·빈 값 표시 오류 |
| 결과 없음: 저장된 실행 없음 | 빈 DB에서 `GET /logs` | tests/test_logs.py::test_empty_list | 실제 (테스트 DB) | 200, "저장된 실행이 없습니다" | 빈 목록에서 오류·빈 화면 |
| 상태 필터 | `?status=ok`, `partial`, `timed_out` | tests/test_logs.py::test_status_filter | 실제 (테스트 DB) | 해당 상태 실행만 표시, 필터 안내 없음 | 필터 무시·잘못된 필터 |
| 결과 없음: 필터 결과 없음 | `ok` 실행만 있을 때 `?status=partial` | tests/test_logs.py::test_status_filter_without_matches | 실제 (테스트 DB) | "저장된 실행이 없습니다", 다른 실행 미표시 | 필터 결과 0건 처리 누락 |
| 허용하지 않는 상태 값 | `?status=bogus`, `OK`, `failed` | tests/test_logs.py::test_unknown_status_shows_full_list | 실제 (테스트 DB) | 200, "알 수 없는 상태 필터"와 전체 목록 | 허용 밖 값을 그대로 질의·400 처리 |
| 정상 처리: 실행 상세 순서·형식 | 에이전트 호출 5건을 역순으로, MCP 호출 3건을 시각 역순으로, 다른 실행의 MCP 기록 1건을 저장 후 `?run=detail-run` | tests/test_logs.py::test_run_detail_orders_and_formats_calls | 실제 (테스트 DB) | 에이전트 호출은 `order` 순, MCP 호출은 `started_at` 순, 행에 도구명·게시글 ID·`ok`/`failed`·오류 코드 또는 `-`·`1001 ms` 형식, 다른 실행 기록 없음 | 정렬 오류, 다른 실행 기록 혼입, 형식 오류 |
| 연속 재시도 회차 | 같은 상세에서 `retry=false → true → true` 세 호출의 행 확인 | tests/test_logs.py::test_retry_label_counts_consecutive_retries | 실제 (테스트 DB) | 첫 호출은 표시 없음, 다음은 "재시도 1회차", 그다음은 "재시도 2회차" | 회차 계산 오류 |
| 같은 글 정상 2회 읽기·MCP 쪽 | 같은 상세에서 같은 글을 `retry=false`로 두 번 읽은 행과 MCP 행(같은 글 연속 실패 포함) 확인 | tests/test_logs.py::test_same_post_without_retry_flag_is_not_marked | 실제 (테스트 DB) | 해당 행 모두 "재시도" 표시 없음 | 도구·글 비교로 재시도를 잘못 계산, MCP 쪽에 재시도 표시 |
| 상세의 도구 호출 없음 | 에이전트·MCP 기록이 모두 없는 실행의 `?run=` | tests/test_logs.py::test_run_detail_without_tool_calls | 실제 (테스트 DB) | "기록된 도구 호출이 없습니다"가 두 번(에이전트·MCP 각각) | 빈 상세에서 오류, MCP 안내 누락 |
| MCP 기록만 없음 | 에이전트 호출 1건만 있는 실행의 `?run=` | tests/test_logs.py::test_run_detail_without_mcp_calls | 실제 (테스트 DB) | 에이전트 호출 표시, "기록된 도구 호출이 없습니다"는 한 번(MCP 쪽) | 한쪽만 비었을 때 안내 오표시 |
| 없는 `run_id` | `?run=missing-run` | tests/test_logs.py::test_unknown_run_keeps_list | 실제 (테스트 DB) | 200, "해당 실행을 찾을 수 없습니다"와 목록 유지 | 없는 실행에서 500·목록 사라짐 |
| DB 조회 실패 | `Collection` 읽기 메서드가 `PyMongoError`를 던지게 함 | tests/test_logs.py::test_database_failure_uses_existing_error | 모의 (DB 오류 주입) | 500, "저장소 요청에 실패했습니다" | DB 오류가 처리되지 않은 예외로 노출 |
| 조회용 인덱스 멱등 생성 | `initialize_database`를 두 번 더 실행 후 `index_information()` 확인 | tests/test_logs.py::test_log_indexes_are_idempotent | 실제 (테스트 DB) | `agent_runs.started_at`, `agent_tool_calls.run_id+order`, `mcp_tool_calls.run_id+started_at` 인덱스 존재, 오류 없음 | 인덱스 누락·재실행 시 충돌 |

최종 검증 결과(1회차, 격리 MongoDB 127.0.0.1:27018): `python -m pytest tests/test_rag_compare.py tests/test_logs.py tests/test_live_llm.py -q -rs` 136 통과·0 실패·4 건너뜀(실제 호출 테스트, `BOARD_TEST_OPENAI=1`로 재실행 시 API 키 미설정으로 건너뜀), 전체 `python -m pytest -q -rs` 225 통과·0 실패·6 건너뜀(실제 호출 4, `BOARD_BROWSER_URL` 필요 브라우저 테스트 2).

### 4-1. 최종 검증 기록

검증 봇이 최종 검증마다 한 줄씩 추가한다. 실패 횟수는 이 표로 센다.

| 회차 | 날짜 | PR·커밋 | 판정 (머지 가능/수정 필요) | 이유 |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-14 | [`401b975`](https://github.com/Snoopykid/Week-16-notice-board/pull/1) (PR #1) | 머지 가능 | 승인 테스트 3개 파일과 명세서 1~4절이 기준본과 동일(`tests/test_logs.py` SHA256 `F2EDA953C826…` 일치), 4절 테스트 함수 모두 존재, conftest 변경 없음. 4절 테스트 18개 모두 통과, 건너뜀 없음 |

## 5. 유저 테스트 검증

사용자가 브라우저에서 따라 할 절차를 기록한다. 직접 확인한 결과에만 확인 완료를 표시한다.

| 테스트 상황 | 확인 방법 | 기대 결과 | 검증 이유 | 확인 완료 |
| --- | --- | --- | --- | --- |
| 정상 처리 | 서버를 `--host 127.0.0.1`로 실행, AI 채팅에서 질문 1~2회 실행 후 게시판 상단 "실행 로그" 클릭 | 최신 실행이 위에 오는 목록(시작 시각, 모드, 의도, 상태, 소요 시간, 도구 호출 수, 실패 코드). 시작 시각은 PC 시계와 같은 `YYYY-MM-DD HH:MM:SS`, 소요 시간은 `1234 ms`, 실패 코드가 없으면 `-` | 목록 누락·정렬 오류, 시간대·형식 오류 | [ ] |
| 실행 상세 | 목록에서 실행 하나 선택 | 같은 페이지 아래에 에이전트 측 호출 표(순서, 도구명, 게시글 ID, `ok`/`failed`와 오류 코드 또는 `-`, 재시도 표시, 소요 시간)와 MCP 서버 측 호출 표 | 상세 표 누락, 에이전트·MCP 기록 불일치 | [ ] |
| 재시도 표시 | 재시도가 있었던 실행(실패 코드가 있는 실행)을 선택 | 실패 직후 다시 부른 호출에만 "재시도 1회차", 첫 호출과 MCP 표에는 표시 없음 | 재시도 표시 누락·오표시 | [ ] |
| 같은 글을 두 번 정상으로 읽은 실행 | 요약 등으로 같은 글을 여러 번 읽은 실행이 있으면 선택(없으면 건너뛰고 표시) | 재시도가 아닌 호출에는 "재시도" 표시 없음 | 같은 도구·글 연속 호출을 재시도로 오표시 | [ ] |
| 상태 필터 | 상태 필터에서 ok, partial, timed_out을 차례로 선택 | 해당 상태의 실행만 표시, 없으면 "저장된 실행이 없습니다" | 필터 오동작 | [ ] |
| 허용하지 않는 상태 값 | 주소창에 `/logs?status=bogus` 입력 | "알 수 없는 상태 필터" 안내와 전체 목록 | 잘못된 값에서 오류 | [ ] |
| 없는 실행 | 주소창에 `/logs?run=없는값` 입력 | "해당 실행을 찾을 수 없습니다"와 목록 | 없는 실행에서 오류 | [ ] |
| 도구 호출 없는 실행 | 도구 호출 수가 0인 실행 선택(없으면 건너뛰고 표시) | 에이전트 쪽과 MCP 쪽에 각각 "기록된 도구 호출이 없습니다" | 빈 상세에서 오류 | [ ] |
| 결과 없음 | 테스트용 빈 DB(`BOARD_MONGODB_DB`를 새 이름으로)로 서버 실행 후 `/logs` | "저장된 실행이 없습니다" | 빈 목록에서 오류 | [ ] |
| 로컬이 아닌 접속 | 같은 네트워크의 다른 기기 또는 PC의 LAN IP로 `--host 0.0.0.0` 실행한 서버의 `/logs` 접속(시연 후 원래 명령으로 재실행) | 일반 404 페이지 | 외부 접속에서 로그 노출 | [ ] |
| 조회 전용 | 화면에 수정·삭제 버튼이 없는지 확인 | 수정·삭제 수단 없음 | 로그 변경 경로 노출 | [ ] |
