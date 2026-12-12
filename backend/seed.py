import argparse
import json
from pathlib import Path

import psycopg

from backend import schedule_store
from backend.db import ROOT, transaction
from backend.validation import (
    AVAILABILITY_FIELDS, EVENT_FIELDS, GOAL_FIELDS, NOTE_BODY, ApiError,
    check_fields, invalid, minute_timestamp,
)


class DatabaseNotEmpty(Exception):
    pass


def array(value):
    if not isinstance(value, list):
        raise ValueError("배열이 필요합니다.")
    return value


def seed_timestamp(value):
    parsed = minute_timestamp(value)
    if not value.endswith("+09:00") or parsed.minute % 15:
        raise ValueError("서울 시각 오프셋과 15분 경계가 필요합니다.")
    return parsed


def read_seed(path):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict) or document.keys() != {"availability", "goals", "appointments"}:
        raise invalid(seed="availability, goals, appointments 필드가 필요합니다.")
    settings = check_fields(document["availability"], AVAILABILITY_FIELDS, AVAILABILITY_FIELDS)
    records = check_fields(
        {"goals": document["goals"], "appointments": document["appointments"]},
        {"goals": array, "appointments": array},
    )
    goals = []
    for record in records["goals"]:
        fields = {**GOAL_FIELDS, "due_at": seed_timestamp, "created_at": seed_timestamp, "notes": array}
        if isinstance(record, dict):
            record = {key: value for key, value in record.items() if key != "attachments"}
        goal = check_fields(record, fields, ("title", "due_at", "created_at"))
        notes = [
            check_fields(note, {"body": NOTE_BODY, "created_at": seed_timestamp}, ("body", "created_at"))
            for note in goal.pop("notes", [])
        ]
        goals.append((goal, notes))
    fields = {**EVENT_FIELDS, "starts_at": seed_timestamp, "ends_at": seed_timestamp}
    appointments = [
        check_fields(record, fields, ("title", "starts_at", "ends_at"))
        for record in records["appointments"]
    ]
    for event in appointments:
        schedule_store.check_event_range(event)
    return settings["windows"], goals, appointments


def load_seed(path):
    windows, goals, appointments = read_seed(path)
    with transaction(write=True) as db:
        setting = schedule_store.get_setting(db)
        has_records = db.execute("""
            SELECT EXISTS (SELECT 1 FROM goals) OR EXISTS (SELECT 1 FROM events)
                OR EXISTS (SELECT 1 FROM availability_windows) AS has_records
        """).fetchone()["has_records"]
        if has_records or setting["version"] != 1:
            raise DatabaseNotEmpty("기존 데이터 또는 활동 시간 설정이 있어 적재를 중단했습니다.")

        schedule_store.save_windows(db, setting, windows)
        schedule_store.update(db, "availability_settings", setting["id"], versioned=True)
        for values, notes in goals:
            goal = schedule_store.insert(db, "goals", updated_at=values["created_at"], **values)
            for note in notes:
                schedule_store.insert(db, "notes", goal_id=goal["id"], updated_at=note["created_at"], **note)
        for event in appointments:
            schedule_store.insert(db, "events", kind="appointment", **event)
    return len(goals), sum(len(notes) for _, notes in goals), len(appointments)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="빈 DB에 시연 데이터를 적재합니다.")
    parser.add_argument("file", type=Path, nargs="?", default=ROOT / "seed/seed.json")
    args = parser.parse_args()
    try:
        counts = load_seed(args.file)
    except DatabaseNotEmpty as error:
        parser.exit(1, f"{error}\n")
    except ApiError as error:
        parser.exit(1, f"seed 필드를 확인해 주세요: {error.details}\n")
    except (OSError, ValueError):
        parser.exit(1, "seed 파일을 읽을 수 없습니다. 파일과 JSON 형식을 확인해 주세요.\n")
    except psycopg.Error:
        parser.exit(1, "seed를 저장하지 못했습니다. DB 연결과 마이그레이션을 확인해 주세요.\n")
    print("목표 {}개, 메모 {}개, 일반 약속 {}개를 적재했습니다.".format(*counts))
