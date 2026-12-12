import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from werkzeug.exceptions import MethodNotAllowed, default_exceptions

from backend import schedule_store
from backend.app import app, http_error
from backend.db import transaction
from backend.migrate import migrate
from backend.seed import DatabaseNotEmpty, load_seed


class PhaseOneTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ["DATABASE_URL"]
        schema_name = f"phase1_test_{uuid4().hex}"
        self.schema = sql.Identifier(schema_name)
        with psycopg.connect(self.url) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.drop_schema)
        # The isolated schema owns all app tables; pgvector is installed in public.
        test_url = make_conninfo(self.url, options=f"-c search_path={schema_name},public")
        self.enterContext(patch.dict(os.environ, {"DATABASE_URL": test_url}))
        migrate()
        self.client = app.test_client()

    def drop_schema(self):
        with psycopg.connect(self.url) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))

    def send(self, method, path, status=200, **values):
        response = self.client.open("/api" + path, method=method, json=values or None)
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        if status == 204:
            self.assertEqual(response.data, b"")
        return response.json

    def create_goal(self):
        return self.send("POST", "/goals", 201, title="  목표  ", due_at="2032-12-31T14:00:00+09:00")

    def create_event(self, start, end, **fields):
        return self.send("POST", "/events", 201, **{"kind": "appointment", "title": "약속", **fields},
                         starts_at=f"2026-12-14T{start}:00+09:00", ends_at=f"2026-12-14T{end}:00+09:00")

    def test_appointment_overlap_and_touching_boundary(self):
        first = self.create_event("09:00", "10:00")["event"]
        adjacent = self.create_event("10:00", "11:00")
        self.assertEqual(adjacent["warnings"], [])
        crossing = self.create_event("09:30", "10:30")
        warning, = crossing["warnings"]
        self.assertEqual(warning["code"], "EVENT_OVERLAP")
        self.assertEqual([item["event_id"] for item in warning["overlaps"]], [first["id"], adjacent["event"]["id"]])
        path = f"/events/{crossing['event']['id']}"
        moved = self.send("PATCH", path, version=1, starts_at="2026-12-14T11:00:00+09:00",
                          ends_at="2026-12-14T12:00:00+09:00")
        self.assertEqual(moved["warnings"], [])
        self.assertEqual(self.send("GET", path)["version"], 2)
        self.send("DELETE", path, 204, version=2)
        items = self.send("GET", "/events?from=2026-12-14T01:00:00Z&to=2026-12-14T02:00:00Z")["items"]
        self.assertEqual([item["id"] for item in items], [adjacent["event"]["id"]])

    def test_concurrent_appointments_get_latest_overlap(self):
        barrier = Barrier(2)

        def create(title):
            with app.test_client() as client:
                barrier.wait(timeout=5)
                return client.post("/api/events", json={
                    "kind": "appointment", "title": title,
                    "starts_at": "2026-12-14T10:00:00+09:00", "ends_at": "2026-12-14T11:00:00+09:00",
                })

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(create, ("A", "B")))
        self.assertEqual([response.status_code for response in responses], [201, 201])
        earlier, later = sorted((response.json for response in responses), key=lambda item: len(item["warnings"]))
        self.assertEqual(earlier["warnings"], [])
        self.assertEqual(later["warnings"][0]["overlaps"][0]["event_id"], earlier["event"]["id"])

    def test_post_events_accepts_only_appointments(self):
        response = self.send("POST", "/events", 422, kind="task", title="준비",
                             starts_at="2026-12-14T09:00:00Z", ends_at="2026-12-14T10:00:00Z")
        self.assertEqual(response["error"]["code"], "VALIDATION_ERROR")
        self.assertIn("kind", response["error"]["details"]["fields"])
        UUID(response["error"]["request_id"])

    def test_notes_update_goal_version_and_reject_stale_writes(self):
        goal = self.create_goal()
        path = f"/goals/{goal['id']}"
        note = self.send("POST", path + "/notes", 201, goal_version=1, body="  메모  ")
        note_path = path + "/notes/" + note["note"]["id"]
        stale = self.send("PATCH", path, 409, version=1, title="이전 화면 제목")
        self.assertEqual(stale["error"]["code"], "VERSION_CONFLICT")
        self.assertEqual(stale["error"]["details"], {"current_version": 2})
        self.assertEqual(self.send("GET", path)["notes"][0]["body"], "  메모  ")
        edited = self.send("PATCH", note_path, goal_version=2, body="수정")
        self.assertEqual(edited["goal_version"], 3)
        self.send("DELETE", note_path, 204, goal_version=3)
        detail = self.send("GET", path)
        self.assertEqual((detail["title"], detail["version"], detail["notes"]), ("  목표  ", 4, []))

    def add_task_event(self, db, goal_id, *, start, end, completed=False):
        task = schedule_store.insert(
            db, "tasks", goal_id=goal_id, title="준비", position=0, estimated_minutes=60, basis="user",
        )
        return schedule_store.insert(
            db, "events", goal_id=goal_id, task_id=task["id"], title="준비 구간",
            kind="task", starts_at=start, ends_at=end, completed=completed,
        )

    def test_goal_deletion_cascades_and_preserves_global_appointment(self):
        goal_id = UUID(self.create_goal()["id"])
        path = f"/goals/{goal_id}"
        event_id = self.create_event("09:00", "10:00")["event"]["id"]
        self.send("POST", path + "/notes", 201, goal_version=1, body="메모")
        self.send("PUT", path + "/availability", goal_version=2, timezone="Asia/Seoul",
                  windows=[{"weekday": 1, "start": "09:00", "end": "18:00"}])
        with transaction(write=True) as db:
            self.add_task_event(db, goal_id, start=datetime(2026, 12, 14, 3, tzinfo=UTC),
                                end=datetime(2026, 12, 14, 4, tzinfo=UTC), completed=True)
        before = self.send("GET", path + "/deletion-preview")
        self.assertEqual(before["counts"], {"tasks": 1, "events": 1, "notes": 1, "files": 0,
                                           "conversations": 0, "chunks": 0})
        self.assertEqual(self.send("GET", path)["completion"]["completed_tasks"], 1)
        self.send("DELETE", path, 204, confirm=True, version=before["version"])
        self.send("GET", path, 404)
        self.send("GET", f"/events/{event_id}")
        with transaction() as db:
            for table in ("tasks", "notes", "availability_windows"):
                row = db.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))).fetchone()
                self.assertEqual(row["n"], 0)
            self.assertIsNone(schedule_store.get_setting(db, goal_id))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM events").fetchone()["n"], 1)

    def test_goal_availability_inherits_and_explicit_empty_overrides(self):
        goal = self.create_goal()
        path = f"/goals/{goal['id']}"
        windows = [{"weekday": 1, "start": "09:00", "end": "18:00"}]
        self.send("PUT", "/availability", version=1, timezone="Asia/Seoul", windows=windows)
        inherited = self.send("GET", path)["availability"]
        self.assertEqual((inherited["inherited"], inherited["windows"], inherited["version"]), (True, windows, 1))
        edited = self.send("PUT", path + "/availability", goal_version=1, timezone="Asia/Seoul", windows=[])
        override = edited["availability"]
        self.assertEqual((override["inherited"], override["windows"], override["version"]), (False, [], 2))
        self.send("DELETE", path + "/availability", 204, goal_version=2)
        self.assertEqual(self.send("GET", path)["availability"], {**inherited, "version": 3})

    def test_availability_cannot_invalidate_future_preparation(self):
        goal_id = UUID(self.create_goal()["id"])
        path = f"/goals/{goal_id}"
        start = (datetime.now(UTC) + timedelta(days=2)).replace(hour=1, minute=0, second=0, microsecond=0)
        windows = [{"weekday": start.isoweekday(), "start": "10:00", "end": "11:00"}]
        self.send("PUT", "/availability", version=1, timezone="Asia/Seoul", windows=windows)
        with transaction(write=True) as db:
            event = self.add_task_event(db, goal_id, start=start, end=start + timedelta(hours=1))
        error = self.send("PUT", path + "/availability", 409, goal_version=1, timezone="Asia/Seoul", windows=[])
        self.assertEqual(error["error"]["code"], "SCHEDULE_INVALIDATED")
        self.assertEqual(error["error"]["details"]["event_ids"], [str(event["id"])])
        self.assertEqual(self.send("GET", path)["availability"]["windows"], windows)

    def test_appointment_can_cover_preparation_but_preparation_cannot_move_into_it(self):
        goal_id = UUID(self.create_goal()["id"])
        start = (datetime.now(UTC) + timedelta(days=2)).replace(hour=1, minute=0, second=0, microsecond=0)
        end = start + timedelta(hours=1)
        with transaction(write=True) as db:
            event = self.add_task_event(db, goal_id, start=start, end=end)
        appointment = self.send("POST", "/events", 201, kind="appointment", title="회의",
                                starts_at=start.isoformat(), ends_at=end.isoformat())
        warning, = appointment["warnings"]
        self.assertEqual(warning["overlaps"][0]["kind"], "task")
        self.assertEqual(warning["overlaps"][0]["event_id"], str(event["id"]))
        path = f"/events/{event['id']}"
        edited = self.send("PATCH", path, version=1, memo="자료 지참")
        self.assertEqual(edited["warnings"][0]["code"], "EVENT_OVERLAP")
        moved = self.send("PATCH", path, 409, version=2,
                          starts_at=(start + timedelta(minutes=15)).isoformat(),
                          ends_at=(end + timedelta(minutes=15)).isoformat())
        self.assertEqual(moved["error"]["code"], "EVENT_CONFLICT")
        self.assertEqual(moved["error"]["details"]["event_ids"], [appointment["event"]["id"]])
        self.assertEqual(self.send("GET", path)["version"], 2)

    def test_seed_preserves_text_and_refuses_second_load(self):
        file = Path(__file__).with_name("seed.json")
        self.assertEqual(load_seed(file), (1, 1, 1))
        with self.assertRaises(DatabaseNotEmpty):
            load_seed(file)
        listing = self.send("GET", "/goals?limit=1")
        self.assertEqual(listing["total"], 1)
        goal = self.send("GET", f"/goals/{listing['items'][0]['id']}")
        self.assertEqual(goal["body"], "  사용자 원문  ")
        self.assertEqual(goal["created_at"], "2026-12-08T01:00:00Z")
        self.assertEqual(goal["notes"][0]["body"], "준비 메모")
        self.assertEqual(goal["files"], [])


class HttpErrorTests(unittest.TestCase):
    def test_http_error_codes_and_optional_allow_header(self):
        with app.app_context():
            cases = {
                400: "INVALID_QUERY",
                404: "NOT_FOUND",
                409: "INVALID_STATE",
                413: "REQUEST_TOO_LARGE",
                415: "UNSUPPORTED_FILE_TYPE",
                422: "VALIDATION_ERROR",
                500: "INTERNAL_ERROR",
                503: "INTERNAL_ERROR",
            }
            for status, code in cases.items():
                with self.subTest(status=status):
                    error = default_exceptions[status](description="internal exception detail")
                    response = app.make_response(http_error(error))
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(response.json["error"]["code"], code)
                    self.assertNotIn("internal exception detail", response.get_data(as_text=True))

            for methods, allow in ((None, None), (["GET", "HEAD"], "GET, HEAD")):
                response = app.make_response(http_error(MethodNotAllowed(valid_methods=methods)))
                self.assertEqual(response.status_code, 405)
                self.assertEqual(response.json["error"]["code"], "METHOD_NOT_ALLOWED")
                self.assertEqual(response.headers.get("Allow"), allow)
