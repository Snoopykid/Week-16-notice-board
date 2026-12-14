def obj(fields, *, optional=()):
    return {
        "type": "object", "properties": fields, "additionalProperties": False,
        "required": [name for name in fields if name not in optional],
    }


def array(items, **limits):
    return {"type": "array", "items": items, **limits}


def enum(*values):
    return {"type": "string", "enum": list(values)}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


TEXT = {"type": "string"}
INTEGER = {"type": "integer", "minimum": 0}
VERSION = {"type": "integer", "minimum": 1}
BOOLEAN = {"type": "boolean"}
UUID = {"type": "string", "format": "uuid"}
TIMESTAMP = {"type": "string", "format": "date-time"}
TITLE = {**TEXT, "minLength": 1, "maxLength": 200}
MEMO = {**TEXT, "maxLength": 20000}
TAGS = array({**TEXT, "minLength": 1, "maxLength": 40}, maxItems=20, uniqueItems=True)
BASIS = enum("source", "estimate", "user")
MINUTES = {"type": "integer", "minimum": 15, "maximum": 10080, "multipleOf": 15}
STATUS = enum("processing", "ready", "failed")
SOURCE_KIND = enum("goal", "note", "file")
FAILURE = nullable(obj({"code": TEXT, "message": TEXT}))

EVENT = obj({
    "id": UUID, "kind": enum("appointment", "task"), "goal_id": nullable(UUID),
    "goal_title": nullable(TITLE), "task_id": nullable(UUID), "title": TITLE, "memo": MEMO,
    "starts_at": TIMESTAMP, "ends_at": TIMESTAMP, "completed": BOOLEAN, "version": VERSION,
    "created_at": TIMESTAMP, "updated_at": TIMESTAMP,
})
TASK_FIELDS = {
    "id": UUID, "title": TITLE, "memo": MEMO, "estimated_minutes": MINUTES,
    "position": INTEGER, "depends_on": array(UUID), "basis": BASIS,
}
TASK = obj({
    **TASK_FIELDS, "goal_id": UUID, "completed_minutes": INTEGER, "remaining_minutes": INTEGER,
    "scheduled_minutes": INTEGER, "unscheduled_minutes": INTEGER, "is_completed": BOOLEAN,
    "segments": array(EVENT),
})
CITATION = obj({
    "source_id": UUID, "chunk_id": nullable(UUID), "kind": SOURCE_KIND, "goal_id": UUID,
    "goal_title": TITLE, "note_id": nullable(UUID), "file_id": nullable(UUID),
    "filename": nullable(TEXT), "page": nullable(VERSION),
    "excerpt": {**TEXT, "minLength": 1, "maxLength": 300},
})
TASK_INPUT = obj({**TASK_FIELDS, "citations": array(CITATION)})
SEGMENT = obj({"task_id": UUID, "starts_at": TIMESTAMP, "ends_at": TIMESTAMP})
SHORTFALL = obj({
    "task_id": UUID, "minutes": MINUTES, "reason": enum("INSUFFICIENT_TIME", "DEPENDENCY_UNSCHEDULED"),
})
CHANGES = obj({
    "remove_event_ids": array(UUID), "preserved_event_ids": array(UUID),
    "removed_task_ids": array(UUID), "before": array(EVENT),
})
OVERLAP = obj({
    "event_id": UUID, "title": TITLE, "kind": enum("appointment", "task"), "goal_id": nullable(UUID),
    "starts_at": TIMESTAMP, "ends_at": TIMESTAMP,
})
WARNING = obj({
    "code": TEXT, "message": TEXT, "source_ids": array(UUID), "overlaps": array(OVERLAP),
}, optional=("source_ids", "overlaps"))
AVAILABILITY = obj({
    "goal_id": nullable(UUID), "version": VERSION, "timezone": enum("Asia/Seoul"), "inherited": BOOLEAN,
    "windows": array(obj({
        "weekday": {"type": "integer", "minimum": 1, "maximum": 7},
        "start": {**TEXT, "pattern": "^(?:[01][0-9]|2[0-3]):(?:00|15|30|45)$"},
        "end": {**TEXT, "pattern": "^(?:(?:[01][0-9]|2[0-3]):(?:00|15|30|45)|24:00)$"},
    })),
})
NOTE = obj({
    "id": UUID, "goal_id": UUID, "body": {**MEMO, "minLength": 1},
    "created_at": TIMESTAMP, "updated_at": TIMESTAMP,
})
FILE = obj({
    "id": UUID, "goal_id": UUID, "original_name": TEXT, "media_type": TEXT,
    "size_bytes": INTEGER, "source_id": UUID, "status": STATUS, "failure": FAILURE, "created_at": TIMESTAMP,
})
SOURCE = obj({
    "id": UUID, "kind": SOURCE_KIND, "note_id": nullable(UUID), "file_id": nullable(UUID),
    "status": STATUS, "failure": FAILURE, "revision": VERSION, "indexed_revision": nullable(VERSION),
})
GOAL_DETAIL = obj({
    "id": UUID, "title": TITLE, "body": {**TEXT, "maxLength": 50000}, "tags": TAGS,
    "due_at": TIMESTAMP, "version": VERSION, "created_at": TIMESTAMP, "updated_at": TIMESTAMP,
    "completion": obj({
        "completed_tasks": INTEGER, "total_tasks": INTEGER,
        "completed_segments": INTEGER, "total_segments": INTEGER,
    }),
    "tasks": array(TASK), "notes": array(NOTE), "files": array(FILE), "sources": array(SOURCE),
    "availability": AVAILABILITY,
})
MATCH = obj({
    "chunk_id": UUID, "score": {"type": "number", "minimum": 0.30, "maximum": 1},
    "content": TEXT, "citation": CITATION,
})
SOURCE_WARNING = obj({
    "source_id": UUID, "goal_id": UUID, "status": enum("processing", "failed"), "code": TEXT,
})

MAX_EVENTS = 5000
MAX_SEGMENTS = 500
PLAN_TASKS = array(TASK_INPUT, minItems=1, maxItems=100)
SCHEMAS = {
    "search_knowledge": (
        obj({
            "query": {**TEXT, "minLength": 1, "maxLength": 10000}, "goal_id": UUID,
            "tags": TAGS, "created_from": TIMESTAMP, "created_to": TIMESTAMP,
        }, optional=("goal_id", "tags", "created_from", "created_to")),
        obj({
            "matches": array(MATCH, maxItems=5), "unavailable_sources": array(SOURCE_WARNING, maxItems=100),
            "unavailable_count": INTEGER, "evidence": obj({"sufficient": BOOLEAN, "reason": TEXT}),
        }),
    ),
    "get_goal": (obj({"goal_id": UUID}), obj({"goal": GOAL_DETAIL})),
    "list_events": (
        obj({"from": TIMESTAMP, "to": TIMESTAMP, "goal_id": UUID}, optional=("goal_id",)),
        obj({"events": array(EVENT, maxItems=MAX_EVENTS)}),
    ),
    "schedule_tasks": (
        obj({"goal_id": UUID, "mode": enum("plan", "replan"), "tasks": PLAN_TASKS}),
        obj({
            "goal_version": VERSION, "feasibility": enum("complete", "partial"), "tasks": PLAN_TASKS,
            "segments": array(SEGMENT, maxItems=MAX_SEGMENTS), "shortfalls": array(SHORTFALL),
            "changes": CHANGES, "warnings": array(WARNING),
        }),
    ),
}


def output_schema(data):
    error = obj({
        "code": TEXT, "message": TEXT, "details": {"type": "object", "additionalProperties": True},
    })
    return {
        **obj({"ok": BOOLEAN, "data": nullable(data), "error": nullable(error)}),
        "oneOf": [
            {"properties": {"ok": {"const": True}, "data": {"type": "object"}, "error": {"type": "null"}}},
            {"properties": {"ok": {"const": False}, "data": {"type": "null"}, "error": {"type": "object"}}},
        ],
    }
