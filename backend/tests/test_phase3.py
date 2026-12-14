import asyncio
import json
import os
import sys
import unittest
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.db import ROOT, transaction
from backend.mcp_tools import call_tool
from backend.planning import place_tasks, schedule_tasks
from backend.tests import test_phase1
from backend.validation import timestamp


MONDAY = "2026-12-14"
RANGE = {"from": f"{MONDAY}T09:00:00+09:00", "to": f"{MONDAY}T12:00:00+09:00"}
VECTOR = [1.0] + [0.0] * 1535


def seoul(hour_minute):
    return timestamp(f"{MONDAY}T{hour_minute}:00+09:00")


def task(position=0, minutes=15, *, task_id=None, depends_on=()):
    return {
        "id": str(task_id or uuid4()), "title": " 자료 조사 ", "memo": " 원문 보존 ",
        "estimated_minutes": minutes, "position": position, "depends_on": list(depends_on),
        "basis": "estimate", "citations": [],
    }


class PhaseThreeTests(unittest.TestCase):
    setUp = test_phase1.PhaseOneTests.setUp
    drop_schema = test_phase1.PhaseOneTests.drop_schema
    send = test_phase1.PhaseOneTests.send
    create_event = test_phase1.PhaseOneTests.create_event
    add_task_event = test_phase1.PhaseOneTests.add_task_event

    def goal(self, due_at=f"{MONDAY}T11:30:00+09:00"):
        return self.send("POST", "/goals", 201, title="발표", body="발표 시간은 10분입니다.", due_at=due_at)

    def availability(self, path, start, end, **version):
        self.send("PUT", path, timezone="Asia/Seoul", windows=[{"weekday": 1, "start": start, "end": end}], **version)

    def assert_failure(self, result, code):
        self.assertEqual(result["ok"], False, result)
        self.assertIsNone(result["data"])
        self.assertEqual(result["error"]["code"], code)
        self.assertEqual(set(result["error"]), {"code", "message", "details"})
        return result["error"]["details"]

    def test_stdio_four_tools_and_shared_http_shapes(self):
        now = datetime.now(UTC)
        goal = self.goal((now + timedelta(days=2)).replace(second=0, microsecond=0).isoformat())
        goal_id = goal["id"]
        self.send("PUT", "/availability", version=1, timezone="Asia/Seoul",
                  windows=[{"weekday": day, "start": "00:00", "end": "24:00"} for day in range(1, 8)])
        self.create_event("09:30", "10:00")
        with transaction(write=True) as db:
            source = db.execute("""
                UPDATE knowledge_sources SET status = 'ready', indexed_revision = revision
                WHERE goal_id = %s RETURNING id, revision
            """, (goal_id,)).fetchone()
            db.execute("""
                INSERT INTO chunks (id, source_id, revision, ordinal, content, embedding)
                VALUES (%s, %s, %s, 0, %s, %s::vector)
            """, (uuid4(), source["id"], source["revision"], "발표 시간은 10분입니다.", str(VECTOR)))

        child = (
            "import runpy; from backend import rag_index; "
            f"rag_index.embed_texts = lambda texts: [{VECTOR!r}] * len(texts); "
            "runpy.run_module('backend.mcp_server', run_name='__main__')"
        )
        server = StdioServerParameters(
            command=sys.executable, args=["-c", child], cwd=ROOT,
            env={"DATABASE_URL": os.environ["DATABASE_URL"], "OPENAI_API_KEY": ""},
        )
        http_goal = self.send("GET", f"/goals/{goal_id}")
        http_events = self.send("GET", "/events?from=2026-12-14T00:00:00Z&to=2026-12-14T03:00:00Z")["items"]

        async def exercise():
            async with asyncio.timeout(25), stdio_client(server) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    definitions = (await session.list_tools()).tools
                    schemas = {tool.name: tool for tool in definitions}
                    self.assertEqual(len(definitions), 4)
                    self.assertEqual(set(schemas), {"search_knowledge", "get_goal", "list_events", "schedule_tasks"})
                    for tool in definitions:
                        for schema in (tool.inputSchema, tool.outputSchema):
                            Draft202012Validator.check_schema(schema)
                            self.assertFalse(schema["additionalProperties"])
                        self.assertNotIn("run_id", tool.inputSchema["properties"])

                    async def invoke(name, arguments, *, success=True):
                        result = await session.call_tool(name, arguments)
                        self.assertEqual(result.isError, not success)
                        content, = result.content
                        self.assertEqual(content.type, "text")
                        self.assertEqual(json.loads(content.text), result.structuredContent)
                        Draft202012Validator(
                            schemas[name].outputSchema, format_checker=Draft202012Validator.FORMAT_CHECKER,
                        ).validate(result.structuredContent)
                        return result.structuredContent

                    search = await invoke("search_knowledge", {"goal_id": goal_id, "query": "발표 시간"})
                    match, = search["data"]["matches"]
                    self.assertEqual(match["citation"]["source_id"], str(source["id"]))
                    self.assertEqual(match["citation"]["excerpt"], "발표 시간은 10분입니다.")
                    self.assertEqual((await invoke("get_goal", {"goal_id": goal_id}))["data"]["goal"], http_goal)
                    self.assertEqual((await invoke("list_events", RANGE))["data"]["events"], http_events)
                    planned_task = {**task(), "basis": "source", "citations": [match["citation"]]}
                    request = {"goal_id": goal_id, "mode": "plan", "tasks": [planned_task]}
                    proposal = await invoke("schedule_tasks", request)
                    self.assertEqual(proposal["data"]["feasibility"], "complete")
                    self.assertEqual(proposal["data"]["tasks"], [planned_task])
                    self.assertEqual(len(proposal["data"]["segments"]), 1)
                    forged = {**match["citation"], "excerpt": "발표는 2시간입니다."}
                    bad_task = {**planned_task, "citations": [forged]}
                    self.assert_failure(await invoke("schedule_tasks", {**request, "tasks": [bad_task]}, success=False),
                                        "VALIDATION_ERROR")
                    self.assert_failure(await invoke("get_goal", {"goal_id": str(uuid4())}, success=False), "NOT_FOUND")
                    self.assert_failure(await invoke("get_goal", {"goal_id": goal_id, "run_id": "extra"}, success=False),
                                        "VALIDATION_ERROR")

        asyncio.run(exercise())

    def test_plan_uses_override_and_union_of_appointments_and_preparation(self):
        goal = self.goal()
        goal_id = UUID(goal["id"])
        self.availability("/availability", "08:00", "18:00", version=1)
        self.availability(f"/goals/{goal_id}/availability", "09:00", "11:30", goal_version=1)
        self.create_event("09:31", "10:04")
        self.create_event("09:45", "10:10")
        other = UUID(self.goal()["id"])
        with transaction(write=True) as db:
            self.add_task_event(db, other, start=seoul("10:30"), end=seoul("10:45"))

        successor = task()
        predecessor = task(1, 45)
        successor["depends_on"] = [predecessor["id"]]
        snapshot = """
            SELECT (SELECT count(*) FROM tasks) AS tasks,
                   (SELECT count(*) FROM events) AS events,
                   to_regclass('plan_proposals')::text AS proposal_table
        """
        with transaction() as db:
            before = db.execute(snapshot).fetchone()
        plan = schedule_tasks(goal_id, "plan", [successor, predecessor],
                              clock=lambda: seoul("09:07") + timedelta(seconds=1))
        self.assertEqual(plan["goal_version"], 2)
        self.assertEqual(plan["feasibility"], "complete")
        self.assertEqual(plan["shortfalls"], [])
        self.assertEqual([entry["id"] for entry in plan["tasks"]], [UUID(successor["id"]), UUID(predecessor["id"])])
        self.assertEqual(
            [(segment["task_id"], segment["starts_at"], segment["ends_at"]) for segment in plan["segments"]],
            [
                (UUID(predecessor["id"]), seoul("09:15"), seoul("09:30")),
                (UUID(predecessor["id"]), seoul("10:15"), seoul("10:30")),
                (UUID(predecessor["id"]), seoul("10:45"), seoul("11:00")),
                (UUID(successor["id"]), seoul("11:00"), seoul("11:15")),
            ],
        )
        with transaction() as db:
            after = db.execute(snapshot).fetchone()
        self.assertEqual(after, before)
        self.assertEqual(self.send("GET", f"/goals/{goal_id}")["version"], 2)

    def test_plan_partial_at_deadline_and_inherited_availability(self):
        goal_id = UUID(self.goal(f"{MONDAY}T09:49:00+09:00")["id"])
        self.availability("/availability", "09:00", "11:00", version=1)
        first = task(minutes=45)
        second = task(1, depends_on=[first["id"]])
        plan = schedule_tasks(goal_id, "plan", [first, second], clock=lambda: seoul("09:15"))
        self.assertEqual(plan["feasibility"], "partial")
        self.assertEqual(plan["segments"], [
            {"task_id": UUID(first["id"]), "starts_at": seoul("09:15"), "ends_at": seoul("09:45")},
        ])
        self.assertEqual(plan["shortfalls"], [
            {"task_id": UUID(first["id"]), "minutes": 15, "reason": "INSUFFICIENT_TIME"},
            {"task_id": UUID(second["id"]), "minutes": 15, "reason": "DEPENDENCY_UNSCHEDULED"},
        ])

    def test_plan_rejects_cycles_and_invalid_task_ids(self):
        goal = self.goal()
        request = {"goal_id": goal["id"], "mode": "plan"}
        first = task()
        second = task(1, depends_on=[first["id"]])
        cycle = [{**first, "depends_on": [second["id"]]}, second]
        self.assert_failure(call_tool("schedule_tasks", {**request, "tasks": cycle}), "INVALID_DEPENDENCY")
        missing = [{**first, "depends_on": [str(uuid4())]}]
        self.assert_failure(call_tool("schedule_tasks", {**request, "tasks": missing}), "INVALID_DEPENDENCY")
        duplicate = [first, task(1, task_id=first["id"])]
        self.assert_failure(call_tool("schedule_tasks", {**request, "tasks": duplicate}), "VALIDATION_ERROR")
        other = self.goal()
        with transaction(write=True) as db:
            used = self.add_task_event(db, UUID(other["id"]), start=seoul("09:00"), end=seoul("09:15"))["task_id"]
        self.assert_failure(call_tool("schedule_tasks", {**request, "tasks": [task(task_id=used)]}), "VALIDATION_ERROR")
        self.assert_failure(call_tool("schedule_tasks", {**request, "goal_id": other["id"], "tasks": [first]}),
                            "INVALID_STATE")
        self.assert_failure(call_tool("schedule_tasks", {**request, "mode": "replan", "tasks": [first]}), "INVALID_STATE")

    def test_list_events_ranges_scope_and_overlaps(self):
        goal = self.goal()
        first = self.create_event("09:00", "10:00")["event"]
        second = self.create_event("09:30", "10:20")["event"]
        with transaction(write=True) as db:
            preparation = self.add_task_event(db, UUID(goal["id"]), start=seoul("09:45"), end=seoul("10:15"))
        result = call_tool("list_events", RANGE)
        self.assertEqual([entry["id"] for entry in result["data"]["events"]],
                         [first["id"], second["id"], str(preparation["id"])])
        scoped = call_tool("list_events", {**RANGE, "goal_id": goal["id"]})
        self.assertEqual([entry["id"] for entry in scoped["data"]["events"]], [str(preparation["id"])])
        self.assert_failure(call_tool("list_events", {**RANGE, "goal_id": str(uuid4())}), "NOT_FOUND")
        for end in (RANGE["from"], "2026-12-14T08:00:00+09:00", "2027-12-16T09:00:00+09:00"):
            with self.subTest(end=end):
                self.assert_failure(call_tool("list_events", {**RANGE, "to": end}), "VALIDATION_ERROR")

    def test_list_events_returns_all_or_errors_at_limit(self):
        start, end = seoul("09:30"), seoul("10:00")
        with transaction(write=True) as db:
            db.execute("""
                INSERT INTO events (id, kind, title, starts_at, ends_at)
                SELECT gen_random_uuid(), 'appointment', '약속', %s, %s FROM generate_series(1, 5000)
            """, (start, end))
        self.assertEqual(len(call_tool("list_events", RANGE)["data"]["events"]), 5000)
        self.create_event("09:00", "10:00")
        details = self.assert_failure(call_tool("list_events", RANGE), "RESULT_TOO_LARGE")
        self.assertEqual(details, {"limit": 5000})


class PlacementUnitTests(unittest.TestCase):
    def test_segment_cap_preserves_shortfall(self):
        start = seoul("09:00")
        step = timedelta(minutes=30)
        events = [
            {"starts_at": start + index * step + timedelta(minutes=15), "ends_at": start + (index + 1) * step}
            for index in range(501)
        ]
        windows = [(day, 0, 1440) for day in range(1, 8)]
        first = task(minutes=10080)
        order = [first, task(1, depends_on=[first["id"]])]
        segments, shortfalls = place_tasks(order, start, start + 502 * step, windows, events)
        self.assertEqual(len(segments), 500)
        self.assertEqual([item["minutes"] for item in shortfalls], [2580, 15])
        self.assertEqual([item["reason"] for item in shortfalls], ["INSUFFICIENT_TIME", "DEPENDENCY_UNSCHEDULED"])
