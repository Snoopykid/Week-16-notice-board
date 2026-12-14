from datetime import timedelta
from uuid import uuid4

from flask import current_app
from psycopg.types.json import Jsonb

from backend import planning, schedule_store as store
from backend.validation import ApiError, invalid, require_version


def current_time(db):
    return db.execute("SELECT statement_timestamp() AS now").fetchone()["now"]


def base_versions(db, goal):
    setting = store.effective_setting(db, goal["id"])
    return {"goal_version": goal["version"], "setting_id": str(setting["id"]),
            "setting_version": setting["version"]}


def stale(proposal_id, reason):
    message = ("제안의 유효기간이 끝났거나 새 초안으로 교체되었습니다." if reason == "EXPIRED"
               else "제안의 기준이 변경되었습니다. 최신 상태에서 다시 요청해 주세요.")
    return ApiError(409, "STALE_PROPOSAL", message, proposal_id=proposal_id, reason=reason)


def get(db, proposal_id, *, lock=False, conversation_id=None, goal_id=None):
    query = "SELECT p.* FROM plan_proposals p"
    params = (proposal_id,)
    if conversation_id is not None:
        query += " JOIN agent_runs r ON r.id = p.run_id WHERE p.id = %s AND r.conversation_id = %s AND p.goal_id = %s"
        params += (conversation_id, goal_id)
    else:
        query += " WHERE p.id = %s"
    return store.require_found(db.execute(query + (" FOR UPDATE OF p" if lock else ""), params).fetchone())


def public(proposal, now):
    status = proposal["status"]
    if status == "draft" and now >= proposal["expires_at"]:
        status = "expired"
    return {**proposal["payload"], "id": proposal["id"], "goal_id": proposal["goal_id"],
            "mode": proposal["mode"], "status": status, "expires_at": proposal["expires_at"]}


def check_draft(db, proposal, now):
    proposal_id = proposal["id"]
    if proposal["status"] == "committed":
        raise ApiError(409, "INVALID_STATE", "이미 확정된 제안입니다.", proposal_id=proposal_id)
    if proposal["status"] == "expired" or now >= proposal["expires_at"]:
        raise stale(proposal_id, "EXPIRED")
    goal = store.get_goal(db, proposal["goal_id"])
    if base_versions(db, goal) != proposal["base_versions"]:
        raise stale(proposal_id, "BASE_CHANGED")
    return goal


def create(db, goal_id, run_id, mode, payload, versions, now, *, proposal_id):
    return store.insert(db, "plan_proposals", id=proposal_id, goal_id=goal_id, run_id=run_id,
                        mode=mode, status="draft", payload=Jsonb(payload), base_versions=Jsonb(versions),
                        created_at=now, expires_at=now + timedelta(minutes=30))


def check_conflicts(db, segments, removed_ids):
    if not segments:
        return
    saved = db.execute("""
        SELECT DISTINCT e.id FROM events e
        JOIN unnest(%s::timestamptz[], %s::timestamptz[]) AS s(starts_at, ends_at)
          ON e.starts_at < s.ends_at AND e.ends_at > s.starts_at
        WHERE NOT (e.id = ANY(%s::uuid[]))
        ORDER BY e.id
    """, ([segment["starts_at"] for segment in segments],
          [segment["ends_at"] for segment in segments], removed_ids)).fetchall()
    indexes = set()
    # Pairwise checks preserve all overlapping request indexes; requests cap segments at 500.
    for index, segment in enumerate(segments):
        for other_index in range(index):
            other = segments[other_index]
            if segment["starts_at"] < other["ends_at"] and other["starts_at"] < segment["ends_at"]:
                indexes.update((index, other_index))
    if saved or indexes:
        details = {"event_ids": [row["id"] for row in saved]}
        if indexes:
            details["segment_indexes"] = sorted(indexes)
        raise ApiError(409, "EVENT_CONFLICT", "준비 구간을 기존 일정과 겹치게 배치할 수 없습니다.", **details)


def validate(db, goal, mode, tasks, segments, now):
    order, completed, changes = planning.prepare_tasks(db, goal["id"], mode, tasks)
    task_ids = {task["id"] for task in tasks}
    for segment in segments:
        if segment["task_id"] not in task_ids:
            raise invalid(segments="제안에 포함된 작업 ID를 사용해 주세요.")
        store.check_event_range(segment)
        minutes = store.duration(segment)
        if segment["starts_at"].astimezone(store.SEOUL).minute % 15 or minutes % 15:
            raise invalid(segments="준비 구간 시작과 길이는 15분 단위여야 합니다.")
        if minutes > 10080:
            raise invalid(segments="작업의 총 배치 시간이 예상 시간을 초과합니다.")
        if segment["starts_at"] < now:
            raise invalid(starts_at="준비 구간은 현재 이후에 배치해 주세요.")

    check_conflicts(db, segments, changes["remove_event_ids"])
    windows, _ = store.effective_windows(db, goal["id"])
    for code, message, condition in (
        ("OUTSIDE_AVAILABILITY", "활동 가능 시간 밖입니다.", lambda event: not store.within_windows(event, windows)),
        ("DEADLINE_EXCEEDED", "준비 구간이 마감 이후에 끝납니다.", lambda event: event["ends_at"] > goal["due_at"]),
    ):
        indexes = [index for index, segment in enumerate(segments) if condition(segment)]
        if indexes:
            raise ApiError(422, code, message, segment_indexes=indexes)
    shortfalls = planning.calculate_shortfalls(order, completed, segments)
    return {
        "goal_version": goal["version"], "feasibility": "partial" if shortfalls else "complete",
        "tasks": tasks, "segments": segments, "shortfalls": shortfalls, "changes": changes,
        "warnings": planning.batch_warnings(now, goal["due_at"], windows),
    }


def edit(db, proposal_id, values):
    proposal = get(db, proposal_id, lock=True)
    now = current_time(db)
    goal = check_draft(db, proposal, now)
    require_version(goal, values["goal_version"])
    tasks = values["tasks"]
    previous = {task["id"]: task for task in proposal["payload"]["tasks"]}
    for task in tasks:
        prior = previous.get(str(task["id"]))
        if prior and any(prior[key] != task[key] for key in ("title", "memo")):
            task["basis"] = "user"
    payload = validate(db, goal, proposal["mode"], tasks, values["segments"], now)
    db.execute("UPDATE plan_proposals SET payload = %s WHERE id = %s",
               (Jsonb(payload, dumps=current_app.json.dumps), proposal_id))
    return public({**proposal, "payload": payload}, now)


def commit(db, proposal_id, values):
    proposal = get(db, proposal_id, lock=True)
    now = current_time(db)
    goal = check_draft(db, proposal, now)
    require_version(goal, values["goal_version"])
    payload = validate(db, goal, proposal["mode"], planning.parse_tasks(proposal["payload"]["tasks"]),
                       planning.parse_segments(proposal["payload"]["segments"]), now)
    if payload["shortfalls"] and not values.get("accept_partial"):
        raise invalid(accept_partial="부족한 준비 시간을 확인해 주세요.")

    goal_id = goal["id"]
    changes = payload["changes"]
    db.execute("DELETE FROM events WHERE id = ANY(%s::uuid[])", (changes["remove_event_ids"],))
    db.execute("DELETE FROM tasks WHERE id = ANY(%s::uuid[])", (changes["removed_task_ids"],))
    tasks_by_id = {task["id"]: task for task in payload["tasks"]}
    task_ids = list(tasks_by_id)
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO tasks (id, goal_id, title, memo, estimated_minutes, position, basis)
            VALUES (%(id)s, %(goal_id)s, %(title)s, %(memo)s, %(estimated_minutes)s, %(position)s, %(basis)s)
            ON CONFLICT (id) DO UPDATE SET title = excluded.title, memo = excluded.memo,
                estimated_minutes = excluded.estimated_minutes, position = excluded.position,
                basis = excluded.basis, updated_at = now()
        """, [{**task, "goal_id": goal_id} for task in tasks_by_id.values()])
        cursor.execute("DELETE FROM task_dependencies WHERE task_id = ANY(%s)", (task_ids,))
        cursor.executemany("""
            INSERT INTO task_dependencies (goal_id, task_id, depends_on_id) VALUES (%s, %s, %s)
        """, [(goal_id, task["id"], predecessor) for task in tasks_by_id.values()
              for predecessor in task["depends_on"]])
        events = [
            {**segment, "id": uuid4(), "goal_id": goal_id,
             "title": tasks_by_id[segment["task_id"]]["title"], "memo": tasks_by_id[segment["task_id"]]["memo"]}
            for segment in payload["segments"]
        ]
        cursor.executemany("""
            INSERT INTO events (id, goal_id, task_id, kind, title, memo, starts_at, ends_at)
            VALUES (%(id)s, %(goal_id)s, %(task_id)s, 'task', %(title)s, %(memo)s, %(starts_at)s, %(ends_at)s)
        """, events)
    goal = store.update(db, "goals", goal_id, versioned=True)
    db.execute("UPDATE plan_proposals SET status = 'committed', committed_at = %s WHERE id = %s", (now, proposal_id))
    return {"proposal_id": proposal_id, "goal_version": goal["version"], "task_ids": task_ids,
            "event_ids": [event["id"] for event in events]}
