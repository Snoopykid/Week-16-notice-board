import argparse
import json
from pathlib import Path

import psycopg

from backend import file_store, knowledge_store, schedule_store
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
            knowledge_store.refresh_source(db, "goal", goal["id"])
            for note in notes:
                saved = schedule_store.insert(db, "notes", goal_id=goal["id"], updated_at=note["created_at"], **note)
                knowledge_store.refresh_source(db, "note", goal["id"], note_id=saved["id"])
        for event in appointments:
            schedule_store.insert(db, "events", kind="appointment", **event)
    return len(goals), sum(len(notes) for _, notes in goals), len(appointments)


def load_attachments(path):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    files_root = (path.parent / "files").resolve()
    added = skipped = 0
    for goal in document["goals"]:
        attachments = goal.get("attachments", [])
        if not attachments:
            continue
        with transaction() as db:
            matches = db.execute("""
                SELECT id FROM goals WHERE title = %s AND created_at = %s LIMIT 2
            """, (goal["title"], seed_timestamp(goal["created_at"]))).fetchall()
        if len(matches) != 1:
            raise invalid(seed="첨부를 연결할 기존 seed 목표를 하나로 식별할 수 없습니다.")
        for relative in array(attachments):
            attachment = (path.parent / relative).resolve()
            if not attachment.is_relative_to(files_root):
                raise invalid(seed="첨부는 seed 파일 폴더에 있어야 합니다.")
            with attachment.open("rb") as stream:
                result = file_store.store_upload(matches[0]["id"], stream, attachment.name, skip_existing=True)
            if result is None:
                skipped += 1
            else:
                added += 1
    return added, skipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="시연 데이터 또는 기존 시연 목표의 첨부를 적재합니다.")
    parser.add_argument("file", type=Path, nargs="?", default=ROOT / "seed/seed.json")
    parser.add_argument("--attachments", action="store_true", help="기존 seed 목표에 첨부 파일을 등록합니다.")
    args = parser.parse_args()
    try:
        counts = load_attachments(args.file) if args.attachments else load_seed(args.file)
    except DatabaseNotEmpty as error:
        parser.exit(1, f"{error}\n")
    except ApiError as error:
        if args.attachments:
            parser.exit(1, f"seed 적재 오류 [{error.code}] {error}\n")
        parser.exit(1, f"seed 필드를 확인해 주세요: {error.details}\n")
    except (OSError, ValueError, KeyError, TypeError):
        parser.exit(1, "seed 파일을 읽을 수 없습니다. 파일과 JSON 형식을 확인해 주세요.\n")
    except psycopg.Error:
        parser.exit(1, "seed를 저장하지 못했습니다. DB 연결과 마이그레이션을 확인해 주세요.\n")
    if args.attachments:
        print("첨부 {}개를 등록했고 기존 파일 {}개를 건너뛰었습니다.".format(*counts))
    else:
        print("목표 {}개, 메모 {}개, 일반 약속 {}개를 적재했습니다.".format(*counts))
