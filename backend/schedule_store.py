from collections import defaultdict
from datetime import datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg import sql

from backend.validation import ApiError, invalid

SEOUL = ZoneInfo("Asia/Seoul")
EVENTS = "SELECT e.*, g.title AS goal_title FROM events e LEFT JOIN goals g ON g.id = e.goal_id"


def require_found(row):
    if row is None:
        raise ApiError(404, "NOT_FOUND", "요청한 항목을 찾을 수 없습니다.")
    return row


def insert(db, table, **values):
    values = {"id": uuid4(), **values}
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, values)),
        sql.SQL(", ").join([sql.Placeholder()] * len(values)),
    )
    return db.execute(query, tuple(values.values())).fetchone()


def update(db, table, row_id, *, versioned=False, **values):
    assignments = [
        sql.SQL("{} = %s").format(sql.Identifier(name)) for name in values
    ]
    assignments.append(sql.SQL("updated_at = now()"))
    if versioned:
        assignments.append(sql.SQL("version = version + 1"))
    query = sql.SQL("UPDATE {} SET {} WHERE id = %s RETURNING *").format(
        sql.Identifier(table), sql.SQL(", ").join(assignments)
    )
    return db.execute(query, (*values.values(), row_id)).fetchone()


def get_goal(db, goal_id):
    return require_found(db.execute("SELECT * FROM goals WHERE id = %s", (goal_id,)).fetchone())


def get_event(db, event_id):
    return require_found(db.execute(EVENTS + " WHERE e.id = %s", (event_id,)).fetchone())


def query_events(db, start, end, goal_id=None, *, limit=None, offset=0, count=False):
    where = " WHERE e.starts_at < %s AND e.ends_at > %s"
    params = (end, start)
    if goal_id is not None:
        get_goal(db, goal_id)
        where += " AND e.goal_id = %s"
        params += (goal_id,)
    total = None
    if count:
        total = db.execute("SELECT count(*) AS total FROM events e" + where, params).fetchone()["total"]
    events = db.execute(
        EVENTS + where + " ORDER BY e.starts_at, e.id LIMIT %s OFFSET %s", (*params, limit, offset),
    ).fetchall()
    return events, total


def list_tasks(db, goal_ids):
    if not goal_ids:
        return {}
    segments = defaultdict(list)
    for event in db.execute(EVENTS + """
        WHERE e.goal_id = ANY(%s) ORDER BY e.starts_at, e.id
    """, (goal_ids,)):
        segments[event["task_id"]].append(event)
    dependencies = defaultdict(list)
    for edge in db.execute("""
        SELECT d.task_id, d.depends_on_id FROM task_dependencies d
        JOIN tasks t ON t.id = d.depends_on_id
        WHERE d.goal_id = ANY(%s) ORDER BY t.position, t.id
    """, (goal_ids,)):
        dependencies[edge["task_id"]].append(edge["depends_on_id"])

    tasks = defaultdict(list)
    for task in db.execute("""
        SELECT id, goal_id, title, memo, estimated_minutes, position, basis
        FROM tasks WHERE goal_id = ANY(%s) ORDER BY position, id
    """, (goal_ids,)):
        task_segments = segments[task["id"]]
        scheduled = sum(duration(segment) for segment in task_segments)
        completed = sum(duration(segment) for segment in task_segments if segment["completed"])
        estimated = task["estimated_minutes"]
        task.update(
            segments=task_segments, depends_on=dependencies[task["id"]],
            completed_minutes=completed, scheduled_minutes=scheduled,
            remaining_minutes=max(estimated - completed, 0),
            unscheduled_minutes=max(estimated - scheduled, 0),
            is_completed=completed >= estimated,
        )
        tasks[task["goal_id"]].append(task)
    return tasks


def goal_summary(goal, tasks):
    segments = [segment for task in tasks for segment in task["segments"]]
    return {**goal, "completion": {
        "completed_tasks": sum(task["is_completed"] for task in tasks),
        "total_tasks": len(tasks),
        "completed_segments": sum(segment["completed"] for segment in segments),
        "total_segments": len(segments),
    }}


def get_setting(db, goal_id=None):
    if goal_id is None:
        return db.execute("SELECT * FROM availability_settings WHERE goal_id IS NULL").fetchone()
    return db.execute("SELECT * FROM availability_settings WHERE goal_id = %s", (goal_id,)).fetchone()


def effective_setting(db, goal_id):
    return get_setting(db, goal_id) or get_setting(db)


def get_windows(db, setting):
    rows = db.execute("""
        SELECT weekday, start_minute, end_minute FROM availability_windows
        WHERE setting_id = %s ORDER BY weekday, start_minute
    """, (setting["id"],))
    return [(row["weekday"], row["start_minute"], row["end_minute"]) for row in rows]


def effective_windows(db, goal_id):
    setting = effective_setting(db, goal_id)
    return get_windows(db, setting), setting["goal_id"] is None


def time_label(minute):
    return f"{minute // 60:02}:{minute % 60:02}"


def availability(goal_id, version, windows, inherited=False):
    return {
        "goal_id": goal_id, "version": version, "timezone": "Asia/Seoul",
        "inherited": inherited,
        "windows": [
            {"weekday": day, "start": time_label(start), "end": time_label(end)}
            for day, start, end in windows
        ],
    }


def save_windows(db, setting, windows):
    db.execute("DELETE FROM availability_windows WHERE setting_id = %s", (setting["id"],))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO availability_windows (id, setting_id, weekday, start_minute, end_minute)
            VALUES (gen_random_uuid(), %s, %s, %s, %s)
        """, [(setting["id"], day, start, end) for day, start, end in windows])


def within_windows(event, windows):
    current = event["starts_at"].astimezone(SEOUL)
    end = event["ends_at"].astimezone(SEOUL)
    while current < end:
        midnight = datetime.combine(current.date(), time.min, SEOUL)
        for day, start, stop in windows:
            if day != current.isoweekday():
                continue
            window_start = midnight + timedelta(minutes=start)
            window_end = midnight + timedelta(minutes=stop)
            if window_start <= current < window_end:
                current = window_end
                if current >= end:
                    return True
        if current.date() == midnight.date():
            return False
    return True


def check_schedule(db, goal_id=None, *, due_at=None, windows=None):
    query = """
        SELECT e.id, e.starts_at, e.ends_at FROM events e
        WHERE e.kind = 'task' AND NOT e.completed AND e.ends_at > statement_timestamp()
    """
    if goal_id is None:
        query += """
            AND NOT EXISTS (SELECT 1 FROM availability_settings a WHERE a.goal_id = e.goal_id)
        """
        params = ()
    else:
        query += " AND e.goal_id = %s"
        params = (goal_id,)
    affected = [
        event["id"] for event in db.execute(query + " ORDER BY e.starts_at, e.id", params)
        if (due_at is not None and event["ends_at"] > due_at)
        or (windows is not None and not within_windows(event, windows))
    ]
    if affected:
        raise ApiError(409, "SCHEDULE_INVALIDATED", "변경하면 기존 준비 구간을 사용할 수 없습니다.",
                       event_ids=affected)


def duration(event):
    return (event["ends_at"] - event["starts_at"]) // timedelta(minutes=1)


def check_event_range(event):
    if event["starts_at"] >= event["ends_at"]:
        raise invalid(ends_at="종료 시각은 시작 시각보다 늦어야 합니다.")


def overlaps(db, event):
    return db.execute("""
        SELECT id AS event_id, title, kind, goal_id, starts_at, ends_at
        FROM events WHERE starts_at < %s AND ends_at > %s AND id <> %s
        ORDER BY starts_at, id
    """, (event["ends_at"], event["starts_at"], event["id"])).fetchall()


def overlap_warnings(conflicts):
    if not conflicts:
        return []
    return [{
        "code": "EVENT_OVERLAP",
        "message": "일정을 저장했지만 다른 일정과 겹칩니다. 기존 일정은 이동하지 않았습니다.",
        "overlaps": conflicts,
    }]


def check_completion_undo(tasks, event, now):
    task = next(task for task in tasks if task["id"] == event["task_id"])
    affected_tasks = []
    affected_events = []
    for successor in tasks:
        if task["id"] not in successor["depends_on"]:
            continue
        for segment in successor["segments"]:
            if segment["completed"]:
                continue
            start = segment["starts_at"]
            covered = task["completed_minutes"] + sum(
                duration(candidate) for candidate in task["segments"]
                if not candidate["completed"] and now < candidate["ends_at"] <= start
            )
            lost = duration(event) if not now < event["ends_at"] <= start else 0
            if covered - lost < task["estimated_minutes"] <= covered:
                affected_tasks.append(successor["id"])
                affected_events.append(segment["id"])
    if affected_events:
        raise ApiError(409, "DEPENDENCY_CONFLICT", "완료를 취소하면 후행 작업의 배치가 깨집니다. 재계획해 주세요.",
                       task_ids=list(dict.fromkeys(affected_tasks)), event_ids=affected_events)


def check_task_move(db, event, conflicts):
    start = event["starts_at"]
    end = event["ends_at"]
    if start.astimezone(SEOUL).minute % 15 or duration(event) % 15:
        raise invalid(starts_at="준비 구간 시작과 길이는 15분 단위여야 합니다.")
    if start < db.execute("SELECT statement_timestamp() AS now").fetchone()["now"]:
        raise invalid(starts_at="준비 구간은 현재 이후에 배치해 주세요.")
    if conflicts:
        raise ApiError(409, "EVENT_CONFLICT", "준비 구간이 다른 일정과 겹칩니다.",
                       event_ids=[item["event_id"] for item in conflicts])
    goal = get_goal(db, event["goal_id"])
    tasks = {task["id"]: task for task in list_tasks(db, [goal["id"]])[goal["id"]]}
    task = tasks[event["task_id"]]
    other_minutes = sum(duration(segment) for segment in task["segments"] if segment["id"] != event["id"])
    new_scheduled_minutes = other_minutes + duration(event)
    if new_scheduled_minutes > task["estimated_minutes"]:
        raise invalid(segments="작업의 총 배치 시간이 예상 시간을 초과합니다.")
    windows, _ = effective_windows(db, goal["id"])
    if not within_windows(event, windows):
        raise ApiError(422, "OUTSIDE_AVAILABILITY", "활동 가능 시간 밖입니다.", event_ids=[event["id"]])
    if end > goal["due_at"]:
        raise ApiError(422, "DEADLINE_EXCEEDED", "준비 구간이 마감 이후에 끝납니다.", event_ids=[event["id"]])
    blocked = [
        predecessor for predecessor in task["depends_on"]
        if tasks[predecessor]["unscheduled_minutes"]
        or any(segment["ends_at"] > start for segment in tasks[predecessor]["segments"])
    ]
    blocked.extend(
        successor["id"] for successor in tasks.values()
        if task["id"] in successor["depends_on"]
        and any(new_scheduled_minutes < task["estimated_minutes"] or segment["starts_at"] < end
                for segment in successor["segments"])
    )
    if blocked:
        raise ApiError(409, "DEPENDENCY_CONFLICT", "준비 구간이 작업의 선후관계를 위반합니다.",
                       task_ids=blocked, event_ids=[event["id"]])
