from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from flask import Flask, request
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

from backend import calendar
from backend.db import transaction
from backend.validation import (
    AVAILABILITY_FIELDS, EVENT_FIELDS, GOAL_FIELDS, NOTE_BODY, ApiError,
    appointment_kind, check_fields, event_query, pagination, positive_version,
    require_confirmation, require_version,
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


@app.errorhandler(ApiError)
def api_error(error):
    return {"error": {
        "code": error.code, "message": str(error), "details": error.details,
        "request_id": str(uuid4()),
    }}, error.status


@app.errorhandler(HTTPException)
def http_error(error):
    if error.code == 404:
        return api_error(ApiError(404, "NOT_FOUND", "요청한 항목을 찾을 수 없습니다."))
    if error.code == 413:
        return api_error(ApiError(413, "REQUEST_TOO_LARGE", "요청 크기가 너무 큽니다."))
    if error.code == 405:
        body, status = api_error(ApiError(405, "METHOD_NOT_ALLOWED", "지원하지 않는 요청 방식입니다."))
        return body, status, {"Allow": ", ".join(error.valid_methods)}
    return api_error(ApiError(error.code, "INVALID_QUERY", "요청을 처리할 수 없습니다."))


@app.errorhandler(Exception)
def unexpected_error(error):
    if isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError)):
        return api_error(ApiError(503, "DB_UNAVAILABLE", "데이터베이스에 연결할 수 없습니다."))
    app.logger.error("Request failed (%s)", type(error).__name__)
    return api_error(ApiError(500, "INTERNAL_ERROR", "서버에서 오류가 발생했습니다."))


def body(validators, *required):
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
        tasks = calendar.list_tasks(db, [goal["id"] for goal in rows])
        items = [calendar.goal_summary(goal, tasks.get(goal["id"], [])) for goal in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.post("/api/goals")
def create_goal():
    values = body(GOAL_FIELDS, "title", "due_at")
    with transaction(write=True) as db:
        goal = calendar.insert(db, "goals", **values)
    return calendar.goal_summary(goal, []), 201


@app.get("/api/goals/<uuid:goal_id>")
def goal_detail(goal_id):
    with transaction() as db:
        goal = calendar.get_goal(db, goal_id)
        tasks = calendar.list_tasks(db, [goal_id]).get(goal_id, [])
        notes = db.execute("""
            SELECT * FROM notes WHERE goal_id = %s ORDER BY created_at DESC, id
        """, (goal_id,)).fetchall()
        windows, inherited = calendar.effective_windows(db, goal_id)
    return {
        **calendar.goal_summary(goal, tasks), "tasks": tasks, "notes": notes,
        "files": [], "sources": [],
        "availability": calendar.availability(goal_id, goal["version"], windows, inherited),
    }


@app.patch("/api/goals/<uuid:goal_id>")
def patch_goal(goal_id):
    values = body({**GOAL_FIELDS, "version": positive_version}, "version")
    version = values.pop("version")
    with transaction(write=True) as db:
        goal = calendar.get_goal(db, goal_id)
        require_version(goal, version)
        if "due_at" in values and values["due_at"] != goal["due_at"]:
            calendar.check_schedule(db, goal_id, due_at=values["due_at"])
        if values:
            goal = calendar.update(db, "goals", goal_id, versioned=True, **values)
        tasks = calendar.list_tasks(db, [goal_id]).get(goal_id, [])
    return calendar.goal_summary(goal, tasks)


@app.get("/api/goals/<uuid:goal_id>/deletion-preview")
def deletion_preview(goal_id):
    with transaction() as db:
        goal = calendar.get_goal(db, goal_id)
        counts = db.execute("""
            SELECT (SELECT count(*) FROM tasks WHERE goal_id = %(goal)s) AS tasks,
                   (SELECT count(*) FROM events WHERE goal_id = %(goal)s) AS events,
                   (SELECT count(*) FROM notes WHERE goal_id = %(goal)s) AS notes,
                   0 AS files, 0 AS conversations, 0 AS chunks
        """, {"goal": goal_id}).fetchone()
    return {"goal_id": goal_id, "version": goal["version"], "counts": counts}


@app.delete("/api/goals/<uuid:goal_id>")
def delete_goal(goal_id):
    values = body({"version": positive_version, "confirm": require_confirmation}, "version", "confirm")
    with transaction(write=True) as db:
        goal = calendar.found(db.execute("SELECT version FROM goals WHERE id = %s FOR UPDATE",
                                         (goal_id,)).fetchone())
        require_version(goal, values["version"])
        db.execute("DELETE FROM goals WHERE id = %s", (goal_id,))
    return "", 204


@app.post("/api/goals/<uuid:goal_id>/notes")
def create_note(goal_id):
    values = body({"goal_version": positive_version, "body": NOTE_BODY}, "goal_version", "body")
    with transaction(write=True) as db:
        require_version(calendar.get_goal(db, goal_id), values["goal_version"])
        note = calendar.insert(db, "notes", goal_id=goal_id, body=values["body"])
        goal = calendar.update(db, "goals", goal_id, versioned=True)
    return {"note": note, "goal_version": goal["version"]}, 201


@app.route("/api/goals/<uuid:goal_id>/notes/<uuid:note_id>", methods=["PATCH", "DELETE"])
def change_note(goal_id, note_id):
    deleting = request.method == "DELETE"
    if deleting:
        values = body({"goal_version": positive_version}, "goal_version")
    else:
        values = body({"goal_version": positive_version, "body": NOTE_BODY}, "goal_version", "body")
    with transaction(write=True) as db:
        goal = calendar.get_goal(db, goal_id)
        calendar.found(db.execute("SELECT id FROM notes WHERE goal_id = %s AND id = %s",
                                  (goal_id, note_id)).fetchone())
        require_version(goal, values["goal_version"])
        if deleting:
            db.execute("DELETE FROM notes WHERE id = %s", (note_id,))
            calendar.update(db, "goals", goal_id, versioned=True)
            return "", 204
        note = calendar.update(db, "notes", note_id, body=values["body"])
        goal = calendar.update(db, "goals", goal_id, versioned=True)
    return {"note": note, "goal_version": goal["version"]}


@app.get("/api/events")
def list_events():
    limit, offset = pagination(request.args)
    start, end, goal_id = event_query(request.args)
    where = " WHERE e.starts_at < %s AND e.ends_at > %s"
    params = (end, start)
    if goal_id is not None:
        where += " AND e.goal_id = %s"
        params += (goal_id,)
    with transaction() as db:
        if goal_id is not None:
            calendar.get_goal(db, goal_id)
        total = db.execute("SELECT count(*) AS total FROM events e" + where, params).fetchone()["total"]
        items = db.execute(calendar.EVENTS + where + " ORDER BY e.starts_at, e.id LIMIT %s OFFSET %s",
                           (*params, limit, offset)).fetchall()
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.post("/api/events")
def create_event():
    values = body({**EVENT_FIELDS, "kind": appointment_kind}, "kind", "title", "starts_at", "ends_at")
    with transaction(write=True) as db:
        calendar.check_event_range(values)
        event_id = uuid4()
        conflicts = calendar.overlaps(db, {"id": event_id, **values})
        event = calendar.insert(db, "events", id=event_id, **values)
    return {"event": {**event, "goal_title": None}, "warnings": calendar.overlap_warnings(conflicts)}, 201


@app.get("/api/events/<uuid:event_id>")
def event_detail(event_id):
    with transaction() as db:
        return calendar.get_event(db, event_id)


@app.patch("/api/events/<uuid:event_id>")
def patch_event(event_id):
    values = body({**EVENT_FIELDS, "version": positive_version}, "version")
    version = values.pop("version")
    with transaction(write=True) as db:
        event = calendar.get_event(db, event_id)
        require_version(event, version)
        moved = any(field in values and values[field] != event[field] for field in ("starts_at", "ends_at"))
        if event["completed"] and moved:
            raise ApiError(409, "INVALID_STATE", "완료한 준비 구간은 시간을 변경할 수 없습니다.",
                           event_ids=[event_id])
        candidate = {**event, **values}
        calendar.check_event_range(candidate)
        conflicts = calendar.overlaps(db, candidate)
        if event["kind"] == "task" and moved:
            calendar.check_task_move(db, candidate, conflicts)
        updated = event
        if values:
            updated = calendar.update(db, "events", event_id, versioned=True, **values)
            if event["goal_id"] is not None:
                calendar.update(db, "goals", event["goal_id"], versioned=True)
    return {
        "event": {**updated, "goal_title": event["goal_title"]},
        "warnings": calendar.overlap_warnings(conflicts),
    }


@app.delete("/api/events/<uuid:event_id>")
def delete_event(event_id):
    values = body({"version": positive_version}, "version")
    with transaction(write=True) as db:
        event = calendar.get_event(db, event_id)
        require_version(event, values["version"])
        if event["completed"]:
            raise ApiError(409, "INVALID_STATE", "완료한 준비 구간은 삭제할 수 없습니다.",
                           event_ids=[event_id])
        db.execute("DELETE FROM events WHERE id = %s", (event_id,))
        if event["goal_id"] is not None:
            calendar.update(db, "goals", event["goal_id"], versioned=True)
    return "", 204


@app.get("/api/availability")
def default_availability():
    with transaction() as db:
        setting = calendar.get_setting(db)
        return calendar.availability(None, setting["version"], calendar.get_windows(db, setting))


@app.put("/api/availability")
def put_default_availability():
    values = body({**AVAILABILITY_FIELDS, "version": positive_version}, "version", "timezone", "windows")
    with transaction(write=True) as db:
        setting = calendar.get_setting(db)
        require_version(setting, values["version"])
        calendar.check_schedule(db, windows=values["windows"])
        calendar.save_windows(db, setting, values["windows"])
        updated = calendar.update(db, "availability_settings", setting["id"], versioned=True)
    return calendar.availability(None, updated["version"], values["windows"])


@app.put("/api/goals/<uuid:goal_id>/availability")
def put_goal_availability(goal_id):
    values = body({**AVAILABILITY_FIELDS, "goal_version": positive_version},
                  "goal_version", "timezone", "windows")
    with transaction(write=True) as db:
        require_version(calendar.get_goal(db, goal_id), values["goal_version"])
        calendar.check_schedule(db, goal_id, windows=values["windows"])
        setting = calendar.get_setting(db, goal_id)
        if setting is None:
            setting = calendar.insert(db, "availability_settings", goal_id=goal_id)
        else:
            calendar.update(db, "availability_settings", setting["id"], versioned=True)
        calendar.save_windows(db, setting, values["windows"])
        goal = calendar.update(db, "goals", goal_id, versioned=True)
    return {
        "availability": calendar.availability(goal_id, goal["version"], values["windows"]),
        "goal_version": goal["version"],
    }


@app.delete("/api/goals/<uuid:goal_id>/availability")
def delete_goal_availability(goal_id):
    values = body({"goal_version": positive_version}, "goal_version")
    with transaction(write=True) as db:
        require_version(calendar.get_goal(db, goal_id), values["goal_version"])
        if calendar.get_setting(db, goal_id) is not None:
            defaults = calendar.get_windows(db, calendar.get_setting(db))
            calendar.check_schedule(db, goal_id, windows=defaults)
            db.execute("DELETE FROM availability_settings WHERE goal_id = %s", (goal_id,))
            calendar.update(db, "goals", goal_id, versioned=True)
    return "", 204
