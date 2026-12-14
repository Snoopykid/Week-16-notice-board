import asyncio
import logging
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from backend import agent, schedule_store
from backend.db import transaction
from backend.validation import ApiError


logger = logging.getLogger(__name__)


def get_conversation(db, conversation_id):
    return schedule_store.require_found(db.execute(
        "SELECT * FROM conversations WHERE id = %s", (conversation_id,),
    ).fetchone())


def redact_goal(db, goal_id):
    db.execute("""
        WITH redacted AS (
            UPDATE messages m SET content = '[삭제된 목표를 참조한 답변입니다.]', citations = '[]'
            FROM conversations c
            WHERE m.conversation_id = c.id AND c.goal_id IS NULL AND m.role = 'assistant'
              AND m.citations @> jsonb_build_array(jsonb_build_object('goal_id', %s::text))
            RETURNING m.id
        )
        UPDATE agent_steps s SET result_summary = NULL, arguments = NULL
        FROM agent_runs r JOIN redacted ON r.response_message_id = redacted.id
        WHERE s.run_id = r.id
    """, (goal_id,))
    db.execute("""
        WITH source_ids AS (
            SELECT array_agg(id::text) AS ids FROM knowledge_sources WHERE goal_id = %s
        ), affected AS (
            SELECT m.id, jsonb_agg(w.value ORDER BY w.ordinal) FILTER (WHERE NOT
                coalesce(w.value->>'code' = 'SOURCE_UNAVAILABLE'
                         AND (w.value->'source_ids') ?| source_ids.ids, false)) AS warnings
            FROM messages m JOIN conversations c ON c.id = m.conversation_id
            CROSS JOIN source_ids
            CROSS JOIN LATERAL jsonb_array_elements(m.warnings) WITH ORDINALITY AS w(value, ordinal)
            WHERE c.goal_id IS NULL AND m.role = 'assistant'
            GROUP BY m.id
            HAVING bool_or(w.value->>'code' = 'SOURCE_UNAVAILABLE' AND (w.value->'source_ids') ?| source_ids.ids)
        )
        UPDATE messages m SET warnings = coalesce(affected.warnings, '[]')
        FROM affected WHERE m.id = affected.id
    """, (goal_id,))


async def execute(values, request_id):
    started_at = datetime.now(UTC)
    deadline = monotonic() + agent.REQUEST_SECONDS
    conversation_id = values["conversation_id"]
    with transaction(deadline=deadline) as db:
        conversation = get_conversation(db, conversation_id)
    goal_id = conversation["goal_id"]
    runner = agent.Agent(goal_id, deadline, started_at)
    request_type = values["type"]
    if request_type == "auto":
        request_type = await runner.classify(values["message"])
        with transaction(deadline=deadline) as db:
            get_conversation(db, conversation_id)
    if request_type in agent.GOAL_TYPES and goal_id is None:
        message = "목표를 선택한 뒤 다시 요청해 주세요."
        raise ApiError(422, "VALIDATION_ERROR", message, fields={"conversation_id": message})
    if request_type in ("plan", "replan"):
        raise ApiError(409, "INVALID_STATE", "계획 기능은 아직 지원하지 않습니다.")

    with transaction(write=True, deadline=deadline) as db:
        get_conversation(db, conversation_id)
        history = db.execute("""
            SELECT role, left(content, 2000) AS content FROM messages
            WHERE conversation_id = %s ORDER BY created_at DESC, id DESC LIMIT 6
        """, (conversation_id,)).fetchall()
        user_message = schedule_store.insert(
            db, "messages", conversation_id=conversation_id, role="user", content=values["message"],
        )
        run = schedule_store.insert(
            db, "agent_runs", request_id=request_id, conversation_id=conversation_id, request_type=request_type,
            request_message_id=user_message["id"], status="running", started_at=started_at,
        )

    try:
        result = await runner.run(request_type, values["message"], list(reversed(history)))
        with transaction(write=True, deadline=deadline) as db:
            get_conversation(db, conversation_id)
            evidence = runner.evidence
            if evidence.source_changed(db):
                result.update(status="limited", content="참고한 자료가 변경되었습니다. 다시 요청해 주세요.",
                              citations=[], event_draft=None, clarification=None)
                result["warnings"] = [
                    {"code": "SOURCE_CHANGED", "message": result["content"]},
                    *(warning for warning in result["warnings"] if warning["code"] != "INSUFFICIENT_EVIDENCE"),
                ]
            if request_type != "event":
                warning = evidence.unavailable_warning(db, goal_id)
                if warning:
                    result["warnings"].append(warning)
            message = schedule_store.insert(
                db, "messages", conversation_id=conversation_id, role="assistant", content=result["content"],
                citations=Jsonb(result["citations"]), tools_used=Jsonb(runner.tools_used),
                warnings=Jsonb(result["warnings"]),
            )
            finish_run(db, run["id"], runner, result["status"], response_message_id=message["id"])
    except Exception as error:
        if isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError)):
            error = ApiError(503, "DB_UNAVAILABLE", "데이터베이스에 연결할 수 없습니다.")
        elif isinstance(error, psycopg.errors.QueryCanceled):
            error = agent.timeout_error()
        elif not isinstance(error, ApiError):
            error = ApiError(500, "INTERNAL_ERROR", "서버에서 오류가 발생했습니다.")
        try:
            with transaction(write=True, deadline=monotonic() + 2) as db:
                get_conversation(db, conversation_id)
                finish_run(db, run["id"], runner, "failed", error_code=error.code)
        except ApiError as missing:
            raise missing from None
        except psycopg.Error:
            logger.error("request_id=%s run_id=%s code=%s", request_id, run["id"], error.code)
        raise error from None

    return {"run_id": run["id"], "request_type": request_type, "status": result["status"], "message": message,
            "proposal_id": None, "event_draft": result["event_draft"], "clarification": result["clarification"]}


def finish_run(db, run_id, runner, status, **fields):
    for step in runner.steps:
        data = {key: Jsonb(value) if key in ("arguments", "result_summary") and value is not None else value
                for key, value in step.items()}
        schedule_store.insert(db, "agent_steps", run_id=run_id, **data)
    db.execute("""
        UPDATE agent_runs SET status = %s, finished_at = %s, response_message_id = %s, error_code = %s
        WHERE id = %s
    """, (status, datetime.now(UTC), fields.get("response_message_id"), fields.get("error_code"), run_id))


def run(values, request_id):
    try:
        return asyncio.run(execute(values, request_id))
    except psycopg.errors.QueryCanceled:
        raise agent.timeout_error() from None
