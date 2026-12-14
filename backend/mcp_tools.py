import logging

import psycopg
from jsonschema import Draft202012Validator

from backend import rag_search, schedule_store
from backend.app import app, get_goal_detail
from backend.db import transaction
from backend.mcp_schemas import MAX_EVENTS, SCHEMAS
from backend.planning import schedule_tasks
from backend.validation import ApiError, check_event_query_range, check_fields, invalid, timestamp

logger = logging.getLogger(__name__)


def get_goal(goal_id):
    fields = check_fields({"goal_id": goal_id}, {"goal_id": rag_search.goal_uuid})
    return {"goal": get_goal_detail(fields["goal_id"])}


def list_events(arguments):
    fields = check_fields(arguments, {"from": timestamp, "to": timestamp, "goal_id": rag_search.goal_uuid})
    start, end = fields["from"], fields["to"]
    check_event_query_range(start, end)
    with transaction() as db:
        events, _ = schedule_store.query_events(db, start, end, fields.get("goal_id"), limit=MAX_EVENTS + 1)
    if len(events) > MAX_EVENTS:
        raise ApiError(422, "RESULT_TOO_LARGE", "조회된 일정이 너무 많습니다.", limit=MAX_EVENTS)
    return {"events": events}


def propose_tasks(goal_id, mode, tasks):
    fields = check_fields({"goal_id": goal_id}, {"goal_id": rag_search.goal_uuid})
    return schedule_tasks(fields["goal_id"], mode, tasks)


def call_tool(name, arguments):
    """Validate tool arguments after the caller enforces the run's goal scope."""
    try:
        if name not in SCHEMAS:
            raise invalid(tool="등록되지 않은 도구입니다.")
        schema_error = next(Draft202012Validator(SCHEMAS[name][0]).iter_errors(arguments), None)
        if schema_error is not None:
            field = ".".join(map(str, schema_error.absolute_path)) or "body"
            raise invalid(**{field: "도구 입력 스키마를 확인해 주세요."})

        if name == "search_knowledge":
            data = rag_search.search_knowledge(**arguments)
        elif name == "get_goal":
            data = get_goal(**arguments)
        elif name == "list_events":
            data = list_events(arguments)
        else:
            data = propose_tasks(**arguments)
        return {"ok": True, "data": app.json.loads(app.json.dumps(data)), "error": None}
    except ApiError as error:
        return failure(error)
    except (psycopg.OperationalError, psycopg.InterfaceError):
        return failure(ApiError(503, "DB_UNAVAILABLE", "데이터베이스에 연결할 수 없습니다."))
    except Exception as error:
        logger.error("MCP tool failed (%s)", type(error).__name__)
        return failure(ApiError(500, "INTERNAL_ERROR", "서버에서 오류가 발생했습니다."))


def failure(error):
    details = app.json.loads(app.json.dumps(error.details))
    return {"ok": False, "data": None, "error": {"code": error.code, "message": str(error), "details": details}}
