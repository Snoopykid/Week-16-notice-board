from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from backend import schedule_store
from backend.db import transaction
from backend.mcp_schemas import MAX_SEGMENTS
from backend.validation import ApiError, check_fields, invalid, string

QUARTER = timedelta(minutes=15)
MINUTE = timedelta(minutes=1)


def parse_tasks(tasks):
    parsed = []
    for index, task in enumerate(tasks):
        prefix = f"tasks.{index}"
        fields = check_fields(
            {"title": task["title"], "memo": task["memo"]},
            {"title": string(200, required=True), "memo": string(20000)},
        )
        if type(task["position"]) is not int or task["position"] != index:
            raise invalid(**{f"{prefix}.position": "배열 순서와 일치해야 합니다."})
        if type(task["estimated_minutes"]) is not int:
            raise invalid(**{f"{prefix}.estimated_minutes": "정수 시간이 필요합니다."})
        try:
            task_id = UUID(task["id"])
            dependencies = [UUID(value) for value in task["depends_on"]]
        except ValueError:
            raise invalid(**{prefix: "작업과 선행 작업 ID는 UUID여야 합니다."}) from None
        parsed.append({**task, **fields, "id": task_id, "depends_on": dependencies})
    if len({task["id"] for task in parsed}) != len(parsed):
        raise invalid(tasks="같은 작업 ID를 두 번 입력할 수 없습니다.")
    return parsed


def dependency_order(tasks):
    remaining = {task["id"]: set(task["depends_on"]) for task in tasks}
    invalid_ids = [
        task["id"] for task in tasks
        if remaining[task["id"]] - remaining.keys()
        or len(remaining[task["id"]]) != len(task["depends_on"])
    ]
    if invalid_ids:
        raise ApiError(422, "INVALID_DEPENDENCY", "선행 작업 ID를 확인해 주세요.", task_ids=invalid_ids)

    order = []
    done = set()
    by_id = {task["id"]: task for task in tasks}
    while remaining:
        ready = next((task_id for task_id, dependencies in remaining.items() if dependencies <= done), None)
        if ready is None:
            raise ApiError(422, "INVALID_DEPENDENCY", "작업 의존성에 순환이 있습니다.", task_ids=list(remaining))
        del remaining[ready]
        done.add(ready)
        order.append(by_id[ready])
    return order


def check_citations(db, goal_id, tasks):
    sources = {}
    for index, task in enumerate(tasks):
        for citation in task["citations"]:
            error = invalid(**{f"tasks.{index}.citations": "목표의 현재 자료와 일치하는 인용이 필요합니다."})
            normalized = dict(citation)
            for field in ("source_id", "chunk_id", "goal_id", "note_id", "file_id"):
                if citation[field] is not None:
                    try:
                        normalized[field] = UUID(citation[field])
                    except ValueError:
                        raise error from None
            if normalized["goal_id"] != goal_id or (
                citation["page"] is not None and type(citation["page"]) is not int
            ):
                raise error

            key = normalized["source_id"], normalized["chunk_id"]
            if key not in sources:
                sources[key] = db.execute("""
                    SELECT s.id AS source_id, c.id AS chunk_id, s.kind, s.goal_id,
                           g.title AS goal_title, s.note_id, s.file_id, f.original_name AS filename,
                           c.page, coalesce(c.content, n.body, g.body) AS content
                    FROM knowledge_sources s JOIN goals g ON g.id = s.goal_id
                    LEFT JOIN notes n ON n.id = s.note_id
                    LEFT JOIN files f ON f.id = s.file_id
                    LEFT JOIN chunks c ON c.source_id = s.id AND c.revision = s.revision AND c.id = %s
                    WHERE s.id = %s AND s.goal_id = %s AND s.status = 'ready'
                      AND (c.id IS NOT NULL OR (%s::uuid IS NULL AND s.kind IN ('goal', 'note')))
                """, (key[1], key[0], goal_id, key[1])).fetchone()
            source = sources[key]
            if (source is None or any(normalized[field] != source[field] for field in normalized if field != "excerpt")
                    or normalized["excerpt"] not in source["content"]):
                raise error


def free_ranges(start, end, occupied):
    for busy_start, busy_end in sorted(occupied):
        if busy_end <= start:
            continue
        if busy_start >= end:
            break
        if start < busy_start:
            yield start, busy_start
        start = max(start, busy_end)
        if start >= end:
            return
    if start < end:
        yield start, end


def quarter_ceiling(instant):
    local = instant.astimezone(schedule_store.SEOUL)
    elapsed = timedelta(minutes=local.minute % 15, seconds=local.second, microseconds=local.microsecond)
    if elapsed:
        return instant + (QUARTER - elapsed)
    return instant


def seoul_date(instant):
    try:
        return instant.astimezone(schedule_store.SEOUL).date()
    except OverflowError:
        return date.max


def available_ranges(start, end, windows, occupied):
    if not windows:
        return
    for gap_start, gap_end in free_ranges(start, end, occupied):
        day = seoul_date(gap_start)
        last_day = seoul_date(gap_end)
        while True:
            midnight = datetime.combine(day, time.min, schedule_store.SEOUL).astimezone(UTC)
            for weekday, begin, finish in windows:
                if day.isoweekday() == weekday:
                    window_start = midnight + begin * MINUTE
                    window_end = midnight + finish * MINUTE
                    if gap_end <= window_start:
                        break
                    if gap_start >= window_end:
                        continue
                    starts_at = quarter_ceiling(max(gap_start, window_start))
                    ends_at = min(window_end, gap_end)
                    if ends_at - starts_at >= QUARTER:
                        yield starts_at, ends_at
            if day == last_day:
                break
            day += timedelta(days=1)


def place_tasks(order, start, end, windows, events):
    occupied = [(event["starts_at"], event["ends_at"]) for event in events]
    finish_times = {}
    segments = []
    shortfalls = []
    for task in order:
        task_id = task["id"]
        remaining = task["estimated_minutes"]
        dependencies = task["depends_on"]
        blocked = any(predecessor not in finish_times for predecessor in dependencies)
        placed = []
        if not blocked and len(segments) < MAX_SEGMENTS:
            earliest = max((finish_times[predecessor] for predecessor in dependencies), default=start)
            for slot_start, slot_end in available_ranges(earliest, end, windows, occupied):
                minutes = min(remaining, (slot_end - slot_start) // QUARTER * 15)
                finish = slot_start + minutes * MINUTE
                if placed and placed[-1][1] == slot_start:
                    placed[-1] = placed[-1][0], finish
                elif len(segments) + len(placed) < MAX_SEGMENTS:
                    placed.append((slot_start, finish))
                else:
                    break
                remaining -= minutes
                if remaining == 0:
                    finish_times[task_id] = finish
                    break
        occupied.extend(placed)
        segments.extend({"task_id": task_id, "starts_at": begin, "ends_at": finish} for begin, finish in placed)
        if remaining:
            shortfalls.append({
                "task_id": task_id, "minutes": remaining,
                "reason": "DEPENDENCY_UNSCHEDULED" if blocked else "INSUFFICIENT_TIME",
            })
    segments.sort(key=lambda segment: segment["starts_at"])
    return segments, shortfalls


def schedule_tasks(goal_id, mode, tasks, *, clock=lambda: datetime.now(UTC)):
    if mode == "replan":
        raise ApiError(409, "INVALID_STATE", "재계획은 아직 지원하지 않습니다.", goal_id=goal_id)
    tasks = parse_tasks(tasks)
    now = clock().astimezone(UTC)
    with transaction() as db:
        goal = schedule_store.get_goal(db, goal_id)
        if db.execute("SELECT 1 FROM tasks WHERE goal_id = %s LIMIT 1", (goal_id,)).fetchone():
            raise ApiError(409, "INVALID_STATE", "이미 작업이 있습니다. 재계획이 필요한 목표입니다.", goal_id=goal_id)
        if db.execute("SELECT 1 FROM tasks WHERE id = ANY(%s) LIMIT 1", ([task["id"] for task in tasks],)).fetchone():
            raise invalid(tasks="이미 사용 중인 작업 ID가 있습니다.")
        order = dependency_order(tasks)
        check_citations(db, goal_id, tasks)
        windows, _ = schedule_store.effective_windows(db, goal_id)
        due_at = goal["due_at"]
        events = schedule_store.query_events(db, now, due_at)[0] if now < due_at and windows else []

    segments, shortfalls = place_tasks(order, now, due_at, windows, events)
    return {
        "goal_version": goal["version"], "feasibility": "partial" if shortfalls else "complete",
        "tasks": tasks, "segments": segments, "shortfalls": shortfalls,
        "changes": {"remove_event_ids": [], "preserved_event_ids": [], "removed_task_ids": [], "before": []},
        "warnings": [],
    }
