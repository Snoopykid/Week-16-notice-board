from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from flask import Flask, g, request, send_file
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

from backend import agent, agent_store, file_store, knowledge_store, planning, proposal_store, rag_index, schedule_store
from backend.db import transaction
from backend.rag_search import goal_uuid
from backend.validation import (
    AVAILABILITY_FIELDS, EVENT_FIELDS, GOAL_FIELDS, NOTE_BODY, ApiError,
    appointment_kind, check_fields, event_query, pagination, positive_version,
    invalid, require_confirmation, require_version, string, uuid_value,
)


class CalendarJSON(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, datetime):
            return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return DefaultJSONProvider.default(value)


app = Flask(__name__)
app.json = CalendarJSON(app)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


def create_app():
    if "knowledge_worker" not in app.extensions:
        rag_index.start_worker()
        app.extensions["knowledge_worker"] = True
    return app


@app.errorhandler(ApiError)
def api_error(error):
    return {"error": {
        "code": error.code, "message": str(error), "details": error.details,
        "request_id": str(g.get("request_id") or uuid4()),
    }}, error.status


@app.errorhandler(HTTPException)
def http_error(error):
    if error.code == 404:
        return api_error(ApiError(404, "NOT_FOUND", "요청한 항목을 찾을 수 없습니다."))
    if error.code == 413:
        return api_error(ApiError(413, "REQUEST_TOO_LARGE", "요청 크기가 너무 큽니다."))
    if error.code == 405:
        payload, status = api_error(ApiError(405, "METHOD_NOT_ALLOWED", "지원하지 않는 요청 방식입니다."))
        headers = {"Allow": ", ".join(error.valid_methods)} if error.valid_methods else {}
        return payload, status, headers
    if error.code >= 500:
        return api_error(ApiError(error.code, "INTERNAL_ERROR", "서버에서 오류가 발생했습니다."))
    code = {
        400: "INVALID_QUERY",
        409: "INVALID_STATE",
        415: "UNSUPPORTED_FILE_TYPE",
        422: "VALIDATION_ERROR",
    }.get(error.code, "HTTP_ERROR")
    return api_error(ApiError(error.code, code, "요청을 처리할 수 없습니다."))


@app.errorhandler(Exception)
def unexpected_error(error):
    if isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError)):
        return api_error(ApiError(503, "DB_UNAVAILABLE", "데이터베이스에 연결할 수 없습니다."))
    app.logger.error("Request failed (%s)", type(error).__name__)
    return api_error(ApiError(500, "INTERNAL_ERROR", "서버에서 오류가 발생했습니다."))


def parse_json_body(validators, *required):
    if not request.is_json:
        raise ApiError(400, "INVALID_JSON", "JSON 요청 본문이 필요합니다.")
    try:
        data = request.get_json()
    except HTTPException as error:
        if error.code != 400:
            raise
        raise ApiError(400, "INVALID_JSON", "JSON 요청 본문을 읽을 수 없습니다.") from None
    return check_fields(data, validators, required)


@app.get("/api/goals")
def list_goals():
    limit, offset = pagination(request.args)
    with transaction() as db:
        total = db.execute("SELECT count(*) AS total FROM goals").fetchone()["total"]
        rows = db.execute("""
            SELECT * FROM goals ORDER BY created_at DESC, id
            LIMIT %s OFFSET %s
        """, (limit, offset)).fetchall()
        tasks = schedule_store.list_tasks(db, [goal["id"] for goal in rows])
        items = [schedule_store.goal_summary(goal, tasks.get(goal["id"], [])) for goal in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.post("/api/goals")
def create_goal():
    values = parse_json_body(GOAL_FIELDS, "title", "due_at")
    with transaction(write=True) as db:
        goal = schedule_store.insert(db, "goals", **values)
        knowledge_store.refresh_source(db, "goal", goal["id"])
    return schedule_store.goal_summary(goal, []), 201


@app.get("/api/goals/<uuid:goal_id>")
def goal_detail(goal_id):
    return get_goal_detail(goal_id)


def get_goal_detail(goal_id):
    with transaction() as db:
        goal = schedule_store.get_goal(db, goal_id)
        tasks = schedule_store.list_tasks(db, [goal_id]).get(goal_id, [])
        notes = db.execute("""
            SELECT * FROM notes WHERE goal_id = %s ORDER BY created_at DESC, id
        """, (goal_id,)).fetchall()
        files = file_store.goal_files(db, goal_id)
        sources = knowledge_store.goal_sources(db, goal_id)
        windows, inherited = schedule_store.effective_windows(db, goal_id)
    return {
        **schedule_store.goal_summary(goal, tasks), "tasks": tasks, "notes": notes,
        "files": files, "sources": sources,
        "availability": schedule_store.availability(goal_id, goal["version"], windows, inherited),
    }


@app.patch("/api/goals/<uuid:goal_id>")
def patch_goal(goal_id):
    values = parse_json_body({**GOAL_FIELDS, "version": positive_version}, "version")
    version = values.pop("version")
    with transaction(write=True) as db:
        goal = schedule_store.get_goal(db, goal_id)
        require_version(goal, version)
        content_changed = any(key != "due_at" and value != goal[key] for key, value in values.items())
        if "due_at" in values and values["due_at"] != goal["due_at"]:
            schedule_store.check_schedule(db, goal_id, due_at=values["due_at"])
        if values:
            goal = schedule_store.update(db, "goals", goal_id, versioned=True, **values)
        if content_changed:
            knowledge_store.refresh_source(db, "goal", goal_id)
        tasks = schedule_store.list_tasks(db, [goal_id]).get(goal_id, [])
    return schedule_store.goal_summary(goal, tasks)


@app.get("/api/goals/<uuid:goal_id>/deletion-preview")
def deletion_preview(goal_id):
    with transaction() as db:
        goal = schedule_store.get_goal(db, goal_id)
        counts = db.execute("""
            SELECT (SELECT count(*) FROM tasks WHERE goal_id = %(goal)s) AS tasks,
                   (SELECT count(*) FROM events WHERE goal_id = %(goal)s) AS events,
                   (SELECT count(*) FROM notes WHERE goal_id = %(goal)s) AS notes,
                   (SELECT count(*) FROM files WHERE goal_id = %(goal)s) AS files,
                   (SELECT count(*) FROM conversations WHERE goal_id = %(goal)s) AS conversations,
                   (SELECT count(*) FROM chunks c JOIN knowledge_sources s ON c.source_id = s.id
                    WHERE s.goal_id = %(goal)s) AS chunks
        """, {"goal": goal_id}).fetchone()
    return {"goal_id": goal_id, "version": goal["version"], "counts": counts}


@app.delete("/api/goals/<uuid:goal_id>")
def delete_goal(goal_id):
    values = parse_json_body({"version": positive_version, "confirm": require_confirmation}, "version", "confirm")
    with transaction(write=True) as db:
        row = db.execute("SELECT version FROM goals WHERE id = %s FOR UPDATE", (goal_id,)).fetchone()
        goal = schedule_store.require_found(row)
        require_version(goal, values["version"])
        file_store.enqueue_deletions(db, goal_id)
        agent_store.redact_goal(db, goal_id)
        db.execute("DELETE FROM goals WHERE id = %s", (goal_id,))
    return "", 204


@app.post("/api/conversations")
def create_conversation():
    values = parse_json_body({"goal_id": lambda value: None if value is None else goal_uuid(value)}, "goal_id")
    with transaction(write=True) as db:
        if values["goal_id"] is not None:
            schedule_store.get_goal(db, values["goal_id"])
        conversation = schedule_store.insert(db, "conversations", **values)
    return conversation, 201


@app.get("/api/conversations")
def list_conversations():
    limit, offset = pagination(request.args)
    goal_id = None
    selectors = set(request.args) & {"goal_id", "scope"}
    if selectors == {"goal_id"} and len(request.args.getlist("goal_id")) == 1:
        try:
            goal_id = goal_uuid(request.args["goal_id"])
        except ValueError as error:
            raise ApiError(400, "INVALID_QUERY", str(error)) from None
    elif selectors != {"scope"} or request.args.getlist("scope") != ["global"]:
        raise ApiError(400, "INVALID_QUERY", "목표 ID 또는 전체 범위 중 하나를 지정해 주세요.")
    with transaction() as db:
        if goal_id is not None:
            schedule_store.get_goal(db, goal_id)
        total = db.execute(
            "SELECT count(*) AS total FROM conversations WHERE goal_id IS NOT DISTINCT FROM %s", (goal_id,),
        ).fetchone()["total"]
        items = db.execute("""
            SELECT * FROM conversations WHERE goal_id IS NOT DISTINCT FROM %s
            ORDER BY created_at DESC, id LIMIT %s OFFSET %s
        """, (goal_id, limit, offset)).fetchall()
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/api/conversations/<uuid:conversation_id>/messages")
def list_messages(conversation_id):
    limit, offset = pagination(request.args)
    with transaction() as db:
        agent_store.get_conversation(db, conversation_id)
        total = db.execute(
            "SELECT count(*) AS total FROM messages WHERE conversation_id = %s", (conversation_id,),
        ).fetchone()["total"]
        items = db.execute("""
            SELECT m.*, r.status, p.id AS proposal_id FROM messages m
            LEFT JOIN agent_runs r ON r.response_message_id = m.id
            LEFT JOIN plan_proposals p ON p.run_id = r.id
            WHERE m.conversation_id = %s ORDER BY m.created_at, m.id LIMIT %s OFFSET %s
        """, (conversation_id, limit, offset)).fetchall()
    for item in items:
        if item["role"] == "assistant":
            item["content"] = agent.redact_content_ids(item["content"])
        if item["status"] != "limited":
            item.pop("status")
        for optional in ("event_draft", "proposal_id"):
            if item[optional] is None:
                item.pop(optional)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


AGENT_FIELDS = {"conversation_id": goal_uuid, "message": string(10000, required=True)}


def request_type(value):
    if value not in ("auto", *agent.TYPES):
        raise ValueError("지원하는 AI 요청 유형을 지정해 주세요.")
    return value


@app.post("/api/agent/run")
def run_agent():
    g.request_id = uuid4()
    values = parse_json_body({**AGENT_FIELDS, "type": request_type, "base_proposal_id": goal_uuid},
                             *AGENT_FIELDS, "type")
    return agent_store.run(values, g.request_id)


@app.post("/api/rag/ask")
def rag_ask():
    g.request_id = uuid4()
    values = parse_json_body(AGENT_FIELDS, *AGENT_FIELDS)
    return agent_store.run({**values, "type": "ask"}, g.request_id)


def boolean(value):
    if type(value) is not bool:
        raise ValueError("true 또는 false를 입력해 주세요.")
    return value


def confirm_plan(value):
    if value is not True:
        raise ValueError("계획 확정을 확인해 주세요.")
    return value


@app.get("/api/plan-proposals/<uuid:proposal_id>")
def get_proposal(proposal_id):
    with transaction() as db:
        proposal = proposal_store.get(db, proposal_id)
        return proposal_store.public(proposal, proposal_store.current_time(db))


@app.patch("/api/plan-proposals/<uuid:proposal_id>")
def patch_proposal(proposal_id):
    fields = {"goal_version": positive_version, "tasks": planning.parse_tasks, "segments": planning.parse_segments}
    values = parse_json_body(fields, *fields)
    with transaction(write=True) as db:
        return proposal_store.edit(db, proposal_id, values)


@app.post("/api/plan-proposals/<uuid:proposal_id>/commit")
def commit_proposal(proposal_id):
    values = parse_json_body({"goal_version": positive_version, "confirm": confirm_plan, "accept_partial": boolean},
                             "goal_version", "confirm")
    with transaction(write=True) as db:
        return proposal_store.commit(db, proposal_id, values)


@app.post("/api/goals/<uuid:goal_id>/notes")
def create_note(goal_id):
    values = parse_json_body({"goal_version": positive_version, "body": NOTE_BODY}, "goal_version", "body")
    with transaction(write=True) as db:
        require_version(schedule_store.get_goal(db, goal_id), values["goal_version"])
        note = schedule_store.insert(db, "notes", goal_id=goal_id, body=values["body"])
        knowledge_store.refresh_source(db, "note", goal_id, note_id=note["id"])
        goal = schedule_store.update(db, "goals", goal_id, versioned=True)
    return {"note": note, "goal_version": goal["version"]}, 201


@app.route("/api/goals/<uuid:goal_id>/notes/<uuid:note_id>", methods=["PATCH", "DELETE"])
def change_note(goal_id, note_id):
    deleting = request.method == "DELETE"
    if deleting:
        values = parse_json_body({"goal_version": positive_version}, "goal_version")
    else:
        values = parse_json_body({"goal_version": positive_version, "body": NOTE_BODY}, "goal_version", "body")
    with transaction(write=True) as db:
        goal = schedule_store.get_goal(db, goal_id)
        row = db.execute("SELECT id FROM notes WHERE goal_id = %s AND id = %s", (goal_id, note_id)).fetchone()
        schedule_store.require_found(row)
        require_version(goal, values["goal_version"])
        if deleting:
            db.execute("DELETE FROM notes WHERE id = %s", (note_id,))
            schedule_store.update(db, "goals", goal_id, versioned=True)
            return "", 204
        note = schedule_store.update(db, "notes", note_id, body=values["body"])
        knowledge_store.refresh_source(db, "note", goal_id, note_id=note_id)
        goal = schedule_store.update(db, "goals", goal_id, versioned=True)
    return {"note": note, "goal_version": goal["version"]}


@app.post("/api/goals/<uuid:goal_id>/files")
def upload_file(goal_id):
    request.max_content_length = file_store.MAX_FILE_SIZE + 1024 * 1024
    if request.mimetype != "multipart/form-data":
        raise invalid(file="multipart 파일 한 개가 필요합니다.")
    uploads = request.files.getlist("file")
    if set(request.files) != {"file"} or len(uploads) != 1:
        raise invalid(file="파일 한 개를 첨부해 주세요.")
    versions = request.form.getlist("goal_version")
    if len(versions) != 1 or set(request.form) != {"goal_version"}:
        raise invalid(goal_version="목표 버전 한 개가 필요합니다.")
    version = versions[0]
    try:
        if not version.isascii() or not version.isdecimal():
            raise ValueError
        version = positive_version(int(version))
    except ValueError:
        raise invalid(goal_version="양의 정수 버전이 필요합니다.") from None
    upload = uploads[0]
    return file_store.store_upload(goal_id, upload.stream, upload.filename, goal_version=version), 201


@app.get("/api/goals/<uuid:goal_id>/files/<uuid:file_id>")
def file_detail(goal_id, file_id):
    with transaction() as db:
        return file_store.get_file(db, goal_id, file_id)


@app.get("/api/goals/<uuid:goal_id>/files/<uuid:file_id>/content")
def download_file(goal_id, file_id):
    with transaction() as db:
        file = schedule_store.require_found(db.execute("""
            SELECT original_name, storage_key, media_type FROM files WHERE goal_id = %s AND id = %s
        """, (goal_id, file_id)).fetchone())
    original = file_store.open_original(file["storage_key"])
    try:
        response = send_file(original, mimetype=file["media_type"], as_attachment=True,
                             download_name=file["original_name"], conditional=False)
    except Exception:
        original.close()
        raise
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.delete("/api/goals/<uuid:goal_id>/files/<uuid:file_id>")
def delete_file(goal_id, file_id):
    values = parse_json_body({"goal_version": positive_version}, "goal_version")
    with transaction(write=True) as db:
        goal = schedule_store.get_goal(db, goal_id)
        file_store.get_file(db, goal_id, file_id)
        require_version(goal, values["goal_version"])
        file_store.enqueue_deletions(db, goal_id, file_id)
        db.execute("DELETE FROM files WHERE id = %s", (file_id,))
        schedule_store.update(db, "goals", goal_id, versioned=True)
    return "", 204


@app.post("/api/goals/<uuid:goal_id>/sources/<uuid:source_id>/retry")
def retry_source(goal_id, source_id):
    parse_json_body({})
    with transaction(write=True) as db:
        row = schedule_store.require_found(db.execute("""
            SELECT status FROM knowledge_sources WHERE goal_id = %s AND id = %s
        """, (goal_id, source_id)).fetchone())
        if row["status"] != "failed":
            raise ApiError(409, "INVALID_STATE", "실패한 자료만 다시 처리할 수 있습니다.",
                           source_id=source_id, status=row["status"])
        source, = knowledge_store.mark_processing(db, [source_id])
    return {"source_id": source["id"], "status": source["status"], "revision": source["revision"]}, 202


@app.get("/api/events")
def list_events():
    limit, offset = pagination(request.args)
    start, end, goal_id = event_query(request.args)
    with transaction() as db:
        items, total = schedule_store.query_events(db, start, end, goal_id, limit=limit, offset=offset, count=True)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.post("/api/events")
def create_event():
    values = parse_json_body({**EVENT_FIELDS, "kind": appointment_kind, "source_message_id": uuid_value},
                             "kind", "title", "starts_at", "ends_at")
    source_message_id = values.pop("source_message_id", None)
    with transaction(write=True) as db:
        if source_message_id is not None:
            message = db.execute("""
                SELECT event_draft_saved_event_id FROM messages
                WHERE id = %s AND role = 'assistant' AND event_draft IS NOT NULL
            """, (source_message_id,)).fetchone()
            if message is None:
                raise invalid(source_message_id="약속 초안이 있는 AI 답변의 ID가 필요합니다.")
            saved_event_id = message["event_draft_saved_event_id"]
            if saved_event_id is not None:
                raise ApiError(409, "INVALID_STATE", "이미 저장한 약속 초안입니다.", event_id=saved_event_id)
        schedule_store.check_event_range(values)
        event_id = uuid4()
        conflicts = schedule_store.overlaps(db, {"id": event_id, **values})
        event = schedule_store.insert(db, "events", id=event_id, **values)
        if source_message_id is not None:
            db.execute("UPDATE messages SET event_draft_saved_event_id = %s WHERE id = %s",
                       (event_id, source_message_id))
    return {"event": {**event, "goal_title": None}, "warnings": schedule_store.overlap_warnings(conflicts)}, 201


@app.get("/api/events/<uuid:event_id>")
def event_detail(event_id):
    with transaction() as db:
        return schedule_store.get_event(db, event_id)


@app.patch("/api/events/<uuid:event_id>/completion")
def complete_event(event_id):
    values = parse_json_body({"version": positive_version, "completed": boolean}, "version", "completed")
    with transaction(write=True) as db:
        event = schedule_store.get_event(db, event_id)
        require_version(event, values["version"])
        if event["kind"] != "task":
            raise invalid(completed="준비 구간만 완료 체크할 수 있습니다.")
        goal_id = event["goal_id"]
        tasks = schedule_store.list_tasks(db, [goal_id])[goal_id]
        goal = schedule_store.get_goal(db, goal_id)
        completed = values["completed"]
        if event["completed"] != completed:
            if not completed:
                schedule_store.check_completion_undo(tasks, event, proposal_store.current_time(db))
            schedule_store.update(db, "events", event_id, versioned=True, completed=completed)
            goal = schedule_store.update(db, "goals", goal_id, versioned=True)
            tasks = schedule_store.list_tasks(db, [goal_id])[goal_id]
        task = next(task for task in tasks if task["id"] == event["task_id"])
        event = next(segment for segment in task["segments"] if segment["id"] == event_id)
        return {"event": event, "task": task, "goal_version": goal["version"],
                "completion": schedule_store.goal_summary(goal, tasks)["completion"],
                "warnings": schedule_store.overlap_warnings(schedule_store.overlaps(db, event))}


@app.patch("/api/events/<uuid:event_id>")
def patch_event(event_id):
    values = parse_json_body({**EVENT_FIELDS, "version": positive_version}, "version")
    version = values.pop("version")
    with transaction(write=True) as db:
        event = schedule_store.get_event(db, event_id)
        require_version(event, version)
        moved = any(field in values and values[field] != event[field] for field in ("starts_at", "ends_at"))
        if event["completed"] and moved:
            raise ApiError(409, "INVALID_STATE", "완료한 준비 구간은 시간을 변경할 수 없습니다.",
                           event_ids=[event_id])
        candidate = {**event, **values}
        schedule_store.check_event_range(candidate)
        conflicts = schedule_store.overlaps(db, candidate)
        if event["kind"] == "task" and moved:
            schedule_store.check_task_move(db, candidate, conflicts)
        updated = event
        if values:
            updated = schedule_store.update(db, "events", event_id, versioned=True, **values)
            if event["goal_id"] is not None:
                schedule_store.update(db, "goals", event["goal_id"], versioned=True)
    return {
        "event": {**updated, "goal_title": event["goal_title"]},
        "warnings": schedule_store.overlap_warnings(conflicts),
    }


@app.delete("/api/events/<uuid:event_id>")
def delete_event(event_id):
    values = parse_json_body({"version": positive_version}, "version")
    with transaction(write=True) as db:
        event = schedule_store.get_event(db, event_id)
        require_version(event, values["version"])
        if event["completed"]:
            raise ApiError(409, "INVALID_STATE", "완료한 준비 구간은 삭제할 수 없습니다.",
                           event_ids=[event_id])
        db.execute("DELETE FROM events WHERE id = %s", (event_id,))
        if event["goal_id"] is not None:
            schedule_store.update(db, "goals", event["goal_id"], versioned=True)
    return "", 204


@app.get("/api/availability")
def default_availability():
    with transaction() as db:
        setting = schedule_store.get_setting(db)
        return schedule_store.availability(None, setting["version"], schedule_store.get_windows(db, setting))


@app.put("/api/availability")
def put_default_availability():
    values = parse_json_body({**AVAILABILITY_FIELDS, "version": positive_version}, "version", "timezone", "windows")
    with transaction(write=True) as db:
        setting = schedule_store.get_setting(db)
        require_version(setting, values["version"])
        schedule_store.check_schedule(db, windows=values["windows"])
        schedule_store.save_windows(db, setting, values["windows"])
        updated = schedule_store.update(db, "availability_settings", setting["id"], versioned=True)
    return schedule_store.availability(None, updated["version"], values["windows"])


@app.put("/api/goals/<uuid:goal_id>/availability")
def put_goal_availability(goal_id):
    values = parse_json_body(
        {**AVAILABILITY_FIELDS, "goal_version": positive_version}, "goal_version", "timezone", "windows",
    )
    with transaction(write=True) as db:
        require_version(schedule_store.get_goal(db, goal_id), values["goal_version"])
        schedule_store.check_schedule(db, goal_id, windows=values["windows"])
        setting = schedule_store.get_setting(db, goal_id)
        if setting is None:
            setting = schedule_store.insert(db, "availability_settings", goal_id=goal_id)
        else:
            schedule_store.update(db, "availability_settings", setting["id"], versioned=True)
        schedule_store.save_windows(db, setting, values["windows"])
        goal = schedule_store.update(db, "goals", goal_id, versioned=True)
    return {
        "availability": schedule_store.availability(goal_id, goal["version"], values["windows"]),
        "goal_version": goal["version"],
    }


@app.delete("/api/goals/<uuid:goal_id>/availability")
def delete_goal_availability(goal_id):
    values = parse_json_body({"goal_version": positive_version}, "goal_version")
    with transaction(write=True) as db:
        require_version(schedule_store.get_goal(db, goal_id), values["goal_version"])
        if schedule_store.get_setting(db, goal_id) is not None:
            defaults = schedule_store.get_windows(db, schedule_store.get_setting(db))
            schedule_store.check_schedule(db, goal_id, windows=defaults)
            db.execute("DELETE FROM availability_settings WHERE goal_id = %s", (goal_id,))
            schedule_store.update(db, "goals", goal_id, versioned=True)
    return "", 204


# 개발자 모드 실험 API는 sandbox 패키지에 분리한다.
from sandbox.routes import sandbox_api  # noqa: E402

app.register_blueprint(sandbox_api)
