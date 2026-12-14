from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from jsonschema import Draft202012Validator

from backend import schedule_store
from backend.db import transaction
from backend.mcp_schemas import MAX_SEGMENTS, PLAN_TASKS, SEGMENT, array
from backend.rag_search import goal_uuid
from backend.validation import ApiError, check_fields, invalid, minute_timestamp, string

QUARTER = timedelta(minutes=15)
MINUTE = timedelta(minutes=1)


def parse_tasks(tasks):
    validate_inputs(tasks, PLAN_TASKS)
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
    return parsed


def validate_inputs(value, schema):
    error = next(Draft202012Validator(schema).iter_errors(value), None)
    if error is not None:
        field = ".".join(map(str, error.absolute_path))
        raise ValueError(f"배열의 작업·구간 필드를 확인해 주세요. {field}".rstrip())


def parse_segments(segments):
    validate_inputs(segments, array(SEGMENT, maxItems=MAX_SEGMENTS))
    return [check_fields(segment, {"task_id": goal_uuid, "starts_at": minute_timestamp, "ends_at": minute_timestamp})
            for segment in segments]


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
                           c.page, coalesce(c.content, n.body, g.title || chr(10) || g.body) AS content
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


def place_tasks(order, start, end, windows, events, completed=None):
    completed = completed if completed is not None else defaultdict(list)
    occupied = [(event["starts_at"], event["ends_at"]) for event in events]
    finish_times = {}
    segments = []
    for task in order:
        task_id = task["id"]
        history = completed[task_id]
        remaining = task["estimated_minutes"] - sum(map(schedule_store.duration, history))
        last_done = max((event["ends_at"] for event in history), default=start)
        if remaining == 0:
            finish_times[task_id] = last_done
            continue
        dependencies = task["depends_on"]
        blocked = any(predecessor not in finish_times for predecessor in dependencies)
        placed = []
        if not blocked and len(segments) < MAX_SEGMENTS and windows and start < end:
            earliest = max((finish_times[predecessor] for predecessor in dependencies), default=start)
            earliest = max(start, earliest)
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
                    finish_times[task_id] = max(finish, last_done)
                    break
        occupied.extend(placed)
        segments.extend({"task_id": task_id, "starts_at": begin, "ends_at": finish} for begin, finish in placed)
    segments.sort(key=lambda segment: segment["starts_at"])
    return segments, calculate_shortfalls(order, completed, segments)


def protect_history(task_ids):
    if task_ids:
        raise ApiError(409, "DEPENDENCY_CONFLICT", "완료 이력과 선후관계를 유지해 주세요.",
                       task_ids=list(dict.fromkeys(task_ids)))


def prepare_tasks(db, goal_id, mode, tasks):
    existing = schedule_store.list_tasks(db, [goal_id]).get(goal_id, [])
    if mode == "plan" and existing:
        raise ApiError(409, "INVALID_STATE", "이미 작업이 있습니다. 재계획을 요청해 주세요.", goal_id=goal_id)
    editable = {task["id"]: task for task in existing if not task["is_completed"]}
    complete = [task for task in existing if task["is_completed"]]
    submitted = {task["id"]: task for task in tasks}
    if len(submitted) != len(tasks):
        raise invalid(tasks="같은 작업 ID를 두 번 입력할 수 없습니다.")
    new_ids = list(submitted.keys() - editable.keys())
    if new_ids and db.execute("SELECT 1 FROM tasks WHERE id = ANY(%s) LIMIT 1", (new_ids,)).fetchone():
        raise invalid(tasks="이미 사용 중인 작업 ID가 있습니다.")

    removed = editable.keys() - submitted.keys()
    protected = [task for task in existing if task["completed_minutes"]]
    protect_history([task["id"] for task in protected
                     if set(task["depends_on"]) & removed
                     or (not task["is_completed"] and (
                         task["id"] in removed
                         or task["estimated_minutes"] != submitted[task["id"]]["estimated_minutes"]
                         or set(task["depends_on"]) != set(submitted[task["id"]]["depends_on"])))])
    order = dependency_order([*tasks, *complete])
    check_citations(db, goal_id, tasks)
    completed = defaultdict(list)
    before = []
    for task in existing:
        for event in task["segments"]:
            if event["completed"]:
                completed[task["id"]].append(event)
            elif not task["is_completed"]:
                before.append(event)
    before.sort(key=lambda event: (event["starts_at"], event["id"]))
    changes = {
        "before": before, "remove_event_ids": [event["id"] for event in before],
        "preserved_event_ids": sorted(event["id"] for events in completed.values() for event in events),
        "removed_task_ids": [task_id for task_id in editable if task_id in removed],
    }
    return order, completed, changes


def batch_warnings(now, due_at, windows):
    warnings = []
    if due_at <= now:
        warnings.append({"code": "DEADLINE_PASSED", "message": "목표 마감이 지나 새 준비 구간을 배치할 수 없습니다."})
    if not windows:
        warnings.append({"code": "NO_AVAILABILITY", "message": "이 목표에 적용되는 활동 시간이 설정되어 있지 않습니다."})
    return warnings


def calculate_shortfalls(order, completed, segments):
    by_task = defaultdict(list)
    for segment in segments:
        by_task[segment["task_id"]].append(segment)
    missing = {}
    finish = {}
    invalid_history = []
    for task in order:
        task_id = task["id"]
        history = completed[task_id]
        new_events = by_task[task_id]
        events = [*history, *new_events]
        minutes = task["estimated_minutes"] - sum(map(schedule_store.duration, events))
        if minutes < 0:
            raise invalid(segments="작업의 총 배치 시간이 예상 시간을 초과합니다.")
        predecessors = task["depends_on"]
        blocked = any(predecessor in missing for predecessor in predecessors)
        latest = max((finish[predecessor] for predecessor in predecessors if predecessor in finish), default=None)
        if history and (blocked or (latest and latest > min(event["starts_at"] for event in history))):
            invalid_history.append(task_id)
        if new_events and (blocked or (latest and latest > min(event["starts_at"] for event in new_events))):
            raise ApiError(409, "DEPENDENCY_CONFLICT", "준비 구간이 작업의 선후관계를 위반합니다.",
                           task_ids=[task_id])
        if minutes:
            missing[task_id] = {"task_id": task_id, "minutes": minutes,
                                "reason": "DEPENDENCY_UNSCHEDULED" if blocked else "INSUFFICIENT_TIME"}
        if events:
            finish[task_id] = max(event["ends_at"] for event in events)
    protect_history(invalid_history)
    return list(missing.values())


def schedule_tasks(goal_id, mode, tasks, *, clock=lambda: datetime.now(UTC)):
    tasks = parse_tasks(tasks)
    now = clock().astimezone(UTC)
    with transaction() as db:
        goal = schedule_store.get_goal(db, goal_id)
        order, completed, changes = prepare_tasks(db, goal_id, mode, tasks)
        windows, _ = schedule_store.effective_windows(db, goal_id)
        due_at = goal["due_at"]
        warnings = batch_warnings(now, due_at, windows)
        events = schedule_store.query_events(db, now, due_at)[0] if not warnings else []
    replaced = set(changes["remove_event_ids"])
    occupied = [event for event in events if event["id"] not in replaced]
    segments, shortfalls = place_tasks(order, now, due_at, windows, occupied, completed)
    return {
        "goal_version": goal["version"], "feasibility": "partial" if shortfalls else "complete",
        "tasks": tasks, "segments": segments, "shortfalls": shortfalls, "changes": changes, "warnings": warnings,
    }
