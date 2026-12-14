import json
import unittest
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from backend import agent, proposal_store, schedule_store
from backend.db import transaction
from backend.mcp_tools import call_tool
from backend.tests import test_phase1, test_phase3, test_phase4


class PhaseFiveTests(unittest.TestCase):
    setUp = test_phase1.PhaseOneTests.setUp
    drop_schema = test_phase1.PhaseOneTests.drop_schema
    send = test_phase1.PhaseOneTests.send
    conversation = test_phase4.PhaseFourTests.conversation
    script = test_phase4.PhaseFourTests.script

    def goal(self, days=3):
        due = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=days)
        return self.send("POST", "/goals", 201, title="발표", due_at=due.isoformat())

    def availability(self):
        self.send("PUT", "/availability", version=1, timezone="Asia/Seoul",
                  windows=[{"weekday": day, "start": "00:00", "end": "24:00"} for day in range(1, 8)])

    def future(self):
        return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)

    def slot(self, task, offset=0, minutes=15):
        start = self.future() + timedelta(minutes=offset)
        return {"task_id": task["id"], "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(minutes=minutes)).isoformat()}

    def draft(self, goal, tasks, mode="plan"):
        data = call_tool("schedule_tasks", {"goal_id": goal["id"], "mode": mode, "tasks": tasks})
        self.assertTrue(data["ok"], data)
        proposal_id = uuid4()
        with transaction(write=True) as db:
            row = schedule_store.get_goal(db, goal["id"])
            proposal_store.create(db, row["id"], None, mode, data["data"],
                                  proposal_store.base_versions(db, row), proposal_store.current_time(db),
                                  proposal_id=proposal_id)
        return f"/plan-proposals/{proposal_id}"

    def commit(self, path, goal, status=200, **fields):
        return self.send("POST", path + "/commit", status, goal_version=goal["version"], confirm=True, **fields)

    def edit(self, path, goal, tasks, segments, status=200):
        return self.send("PATCH", path, status, goal_version=goal["version"], tasks=tasks, segments=segments)

    def appointment(self, slot):
        return self.send("POST", "/events", 201, kind="appointment", title="약속",
                         starts_at=slot["starts_at"], ends_at=slot["ends_at"])["event"]

    def test_independent_batch_warnings_and_partial_commit(self):
        goal = self.goal(days=-1)
        task = test_phase3.task(minutes=60)
        path = self.draft(goal, [task])
        draft = self.send("GET", path)
        self.assertEqual([item["code"] for item in draft["warnings"]], ["DEADLINE_PASSED", "NO_AVAILABILITY"])
        self.assertEqual(draft["segments"], [])
        self.assertEqual(draft["shortfalls"][0]["minutes"], 60)
        edited = self.edit(path, goal, [task], [])
        self.assertEqual(edited["warnings"], draft["warnings"])
        self.assertEqual(self.commit(path, goal, 422)["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(self.commit(path, goal, accept_partial=True)["task_ids"], [task["id"]])

    def test_patch_new_referenced_uuid_and_commit_with_unrelated_event(self):
        self.availability()
        goal = self.goal()
        first = test_phase3.task()
        second = test_phase3.task(1, depends_on=[first["id"]])
        path = self.draft(goal, [first])
        original = self.send("GET", path)
        slots = [self.slot(first), self.slot(second, offset=15)]
        updated = self.edit(path, goal, [first, second], slots)
        self.assertEqual(updated["expires_at"], original["expires_at"])
        self.assertEqual(updated["tasks"][1]["depends_on"], [first["id"]])
        duplicate = {**second, "id": first["id"]}
        error = self.edit(path, goal, [first, duplicate], slots, 422)["error"]
        self.assertIn("tasks", error["details"]["fields"])
        self.appointment(self.slot(second, offset=60))
        saved = self.commit(path, goal)
        self.assertEqual(saved["task_ids"], [first["id"], second["id"]])
        self.assertEqual(len(saved["event_ids"]), 2)
        self.assertEqual(self.send("GET", path)["status"], "committed")
        self.assertEqual(self.commit(path, goal, 409)["error"]["code"], "INVALID_STATE")
        self.assertEqual(self.send("GET", "/goals/" + goal["id"])["tasks"][1]["depends_on"], [first["id"]])

    def test_commit_conflicts_and_repair(self):
        self.availability()
        goal = self.goal()
        first, second = test_phase3.task(), test_phase3.task(1)
        path = self.draft(goal, [first, second])
        slots = [self.slot(first), self.slot(second, offset=15)]
        self.edit(path, goal, [first, second], slots)
        event = self.appointment(slots[0])
        error = self.commit(path, goal, 409)["error"]
        self.assertEqual(error["code"], "EVENT_CONFLICT")
        self.assertEqual(error["details"]["event_ids"], [event["id"]])
        overlap = self.edit(path, goal, [first, second], [slots[0], self.slot(second)], 409)["error"]
        self.assertEqual(overlap["details"]["segment_indexes"], [0, 1])
        self.assertEqual(self.send("GET", path)["status"], "draft")
        self.assertEqual(self.send("GET", "/goals/" + goal["id"])["tasks"], [])
        self.edit(path, goal, [first, second], [self.slot(first, offset=30), slots[1]])
        self.commit(path, goal)

    def test_expiry_setting_change_and_request_version(self):
        goal = self.goal()
        task = test_phase3.task()
        expiring = self.draft(goal, [task])
        changing = self.draft(goal, [task])
        self.assertEqual(self.commit(changing, {**goal, "version": 2}, 409)["error"]["code"], "VERSION_CONFLICT")
        with transaction(write=True) as db:
            db.execute("UPDATE plan_proposals SET expires_at = now() WHERE id = %s", (expiring.rsplit("/", 1)[1],))
        self.assertEqual(self.send("GET", expiring)["status"], "expired")
        self.assertEqual(self.commit(expiring, goal, 409)["error"]["details"]["reason"], "EXPIRED")
        self.availability()
        self.assertEqual(self.commit(changing, goal, 409)["error"]["details"]["reason"], "BASE_CHANGED")

    def test_replan_removes_only_unstarted_and_preserves_partial(self):
        self.availability()
        goal = self.goal()
        goal_id = UUID(goal["id"])
        start = self.future()
        with transaction(write=True) as db:
            add = test_phase1.PhaseOneTests.add_task_event
            done = add(self, db, goal_id, start=start, end=start + timedelta(minutes=15), completed=True)
            unstarted = add(self, db, goal_id, start=start + timedelta(minutes=15), end=start + timedelta(minutes=30))
        partial = test_phase3.task(task_id=done["task_id"], minutes=60)
        path = self.draft(goal, [partial], mode="replan")
        changes = self.send("GET", path)["changes"]
        self.assertEqual(changes["removed_task_ids"], [str(unstarted["task_id"])])
        self.assertEqual(changes["preserved_event_ids"], [str(done["id"])])
        self.assertEqual(changes["remove_event_ids"], [str(unstarted["id"])])
        self.assertEqual(changes["before"][0]["id"], str(unstarted["id"]))
        self.assertEqual(self.edit(path, goal, [test_phase3.task()], [], 409)["error"]["code"], "DEPENDENCY_CONFLICT")
        changed = {**partial, "estimated_minutes": 45}
        self.assertEqual(self.edit(path, goal, [changed], [], 409)["error"]["code"], "DEPENDENCY_CONFLICT")
        self.send("GET", "/events/" + str(unstarted["id"]))
        self.edit(path, goal, [partial], [self.slot(partial, offset=15, minutes=45)])
        self.commit(path, goal)
        self.assertTrue(self.send("GET", "/events/" + str(done["id"]))["completed"])
        self.send("GET", "/events/" + str(unstarted["id"]), 404)

    def test_completion_versions_overlap_and_cancellation(self):
        self.availability()
        goal = self.goal()
        first = test_phase3.task()
        successor = test_phase3.task(1, depends_on=[first["id"]])
        path = self.draft(goal, [first, successor])
        self.edit(path, goal, [first, successor], [self.slot(first), self.slot(successor, offset=15)])
        saved = self.commit(path, goal)
        first_id, successor_id = saved["event_ids"]
        endpoint = f"/events/{first_id}/completion"
        appointment = self.appointment(self.slot(first))
        completed = self.send("PATCH", endpoint, version=1, completed=True)
        self.assertTrue(completed["task"]["is_completed"])
        self.assertEqual(completed["completion"]["completed_segments"], 1)
        self.assertEqual(completed["warnings"][0]["overlaps"][0]["event_id"], appointment["id"])
        self.assertEqual(completed, self.send("PATCH", endpoint, version=2, completed=True))
        self.assertEqual(self.send("PATCH", endpoint, 409, version=1, completed=True)["error"]["code"],
                         "VERSION_CONFLICT")
        self.send("PATCH", f"/events/{appointment['id']}/completion", 422, version=1, completed=True)
        # A future slot can still supply all 15 minutes before the successor.
        self.assertFalse(self.send("PATCH", endpoint, version=2, completed=False)["event"]["completed"])
        self.send("PATCH", endpoint, version=3, completed=True)
        with transaction(write=True) as db:
            db.execute("""
                UPDATE events SET starts_at = starts_at - interval '2 days', ends_at = ends_at - interval '2 days'
                WHERE id = %s
            """, (first_id,))
        error = self.send("PATCH", endpoint, 409, version=4, completed=False)["error"]
        self.assertEqual(error["code"], "DEPENDENCY_CONFLICT")
        self.assertEqual(error["details"], {"task_ids": [successor["id"]], "event_ids": [successor_id]})
        self.assertTrue(self.send("GET", f"/events/{first_id}")["completed"])

    def plan_calls(self, task):
        call = test_phase4.Call
        return test_phase4.response(
            call("get_goal", goal_id=str(uuid4())),
            call("list_events", goal_id=str(uuid4()), **{
                "from": self.future().isoformat(), "to": (self.future() + timedelta(days=1)).isoformat(),
            }),
            call("schedule_tasks", goal_id=str(uuid4()), mode="replan", tasks=[task]),
        )

    def test_agent_plan_stores_only_canonical_citations_read_this_run(self):
        self.availability()
        test_phase4.PhaseFourTests.fake_embedding(self)
        goal_id, reference = test_phase4.PhaseFourTests.goal(self)
        _, unread = test_phase4.PhaseFourTests.goal(self)
        conversation = self.conversation(goal_id)
        call = test_phase4.Call
        get_goal, list_events, _ = self.plan_calls(test_phase3.task()).output
        canonical = {}

        def schedule(**params):
            outputs = [json.loads(item["output"])["quoted_data"] for item in params["items"]
                       if item.get("type") == "function_call_output"]
            canonical["chunk"] = outputs[-1]["matches"][0]["citation"]
            canonical["goal"] = outputs[0]["documents"][0]["citation"]
            self.assertEqual(canonical["chunk"]["excerpt"], test_phase4.BODY)
            self.assertEqual(canonical["goal"]["chunk_id"], None)
            submitted = [
                [{**canonical["chunk"], "excerpt": "모델이 바꾼 문장"}],
                [reference, {**unread, "chunk_id": None}, unread, {"source_id": reference["source_id"]}],
                [{"source_id": reference["source_id"], "chunk_id": None}],
                [{**reference, "chunk_id": str(uuid4())}],
            ]
            tasks = [{**test_phase3.task(index), "basis": "source", "citations": citations}
                     for index, citations in enumerate(submitted)]
            return test_phase4.response(call("schedule_tasks", tasks=tasks))

        with self.script(test_phase4.response(get_goal, list_events, call("search_knowledge", query="발표 시간")),
                         schedule, test_phase4.answer()):
            result = self.send("POST", "/agent/run", conversation_id=conversation, type="plan", message="발표 계획")
        self.assertEqual(result["status"], "succeeded")
        self.assertIsNotNone(result["proposal_id"])
        proposal = self.send("GET", "/plan-proposals/" + result["proposal_id"])
        self.assertEqual([task["citations"] for task in proposal["tasks"]],
                         [[canonical["chunk"]], [canonical["chunk"]], [canonical["goal"]], []])
        self.assertEqual([task["basis"] for task in proposal["tasks"]], ["source", "source", "source", "estimate"])

    def test_agent_invalid_schedule_arguments_explain_field_without_echoing_input(self):
        goal = self.goal()
        conversation = self.conversation(goal["id"])
        invalid_task = {**test_phase3.task(), "estimated_minutes": "private model input"}

        def check_error(**params):
            error = json.loads(params["items"][-1]["output"])["error"]
            self.assertEqual(error["code"], "VALIDATION_ERROR")
            self.assertIn("tasks.0.estimated_minutes", error["message"])
            self.assertIn("integer", error["message"])
            self.assertNotIn("private model input", json.dumps(error))
            return test_phase4.answer()

        with self.script(self.plan_calls(invalid_task), check_error):
            result = self.send("POST", "/agent/run", conversation_id=conversation, type="plan", message="발표 계획")
        self.assertIsNone(result["proposal_id"])
        with transaction() as db:
            step = db.execute("SELECT arguments, error_code FROM agent_steps WHERE tool_name = 'schedule_tasks'").fetchone()
        self.assertEqual(step, {"arguments": None, "error_code": "VALIDATION_ERROR"})

    def test_agent_plan_and_atomic_revision(self):
        self.availability()
        goal = self.goal()
        conversation_id = self.conversation(goal["id"])
        first = test_phase3.task()
        request = {"conversation_id": conversation_id, "type": "plan", "message": "발표 준비를 계획해 주세요."}
        with self.script(self.plan_calls(first), test_phase4.answer()):
            result = self.send("POST", "/agent/run", **request)
        old_id = result["proposal_id"]
        old_path = "/plan-proposals/" + old_id
        self.assertEqual(result["message"]["tools_used"], ["get_goal", "list_events", "schedule_tasks"])
        with transaction() as db:
            arguments = db.execute("""
                SELECT tool_name, arguments FROM agent_steps WHERE tool_name IS NOT NULL
            """).fetchall()
        for step in arguments:
            args = step["arguments"]
            if step["tool_name"] == "list_events":
                self.assertNotIn("goal_id", args)
            else:
                self.assertEqual(args["goal_id"], goal["id"])
        self.assertEqual(self.send("GET", f"/conversations/{conversation_id}/messages")["items"][-1]["proposal_id"], old_id)
        revision = {**request, "base_proposal_id": old_id, "type": "auto", "message": "작업 이름만 바꿔 주세요."}
        with self.script() as model:
            self.send("POST", "/agent/run", 404, **{**revision, "conversation_id": self.conversation(goal["id"])})
            error = self.send("POST", "/agent/run", 422, **{**revision, "type": "replan"})["error"]
            self.assertIn("type", error["details"]["fields"])
            model.assert_not_called()
        with self.script(test_phase4.answer()):
            failed = self.send("POST", "/agent/run", **revision)
        self.assertIsNone(failed["proposal_id"])
        self.assertEqual(self.send("GET", old_path)["status"], "draft")
        self.assertEqual(self.send("GET", f"/conversations/{conversation_id}/messages")["items"][-1]["status"], "limited")
        chosen = {**first, "title": "직접 편집한 이름"}
        self.edit(old_path, goal, [chosen], [self.slot(first)])

        def inspect_context(**params):
            self.assertIn(chosen["title"], params["instructions"])
            self.assertEqual(params["items"][-1]["content"], revision["message"])
            self.assertLessEqual(len(params["items"]), 7)
            return self.plan_calls({**chosen, "title": "대화로 편집한 이름"})

        with self.script(inspect_context, test_phase4.answer()):
            updated = self.send("POST", "/agent/run", **revision)
        self.assertNotEqual(updated["proposal_id"], old_id)
        self.assertEqual(updated["request_type"], "plan")
        self.assertEqual(self.send("GET", old_path)["status"], "expired")
        self.assertEqual(self.commit(old_path, goal, 409)["error"]["details"]["reason"], "EXPIRED")
        updated_path = "/plan-proposals/" + updated["proposal_id"]
        self.commit(updated_path, goal)
        with self.script() as model:
            self.send("POST", "/agent/run", 409, **request)
            model.assert_not_called()
        with self.script(self.plan_calls(first), test_phase4.answer()):
            replanned = self.send("POST", "/agent/run", **{**request, "type": "replan"})
        self.assertEqual(self.send("GET", "/plan-proposals/" + replanned["proposal_id"])["mode"], "replan")

    def test_concurrent_base_edit_during_model_does_not_expire_draft(self):
        self.availability()
        goal = self.goal()
        conversation = self.conversation(goal["id"])
        task = test_phase3.task()
        request = {"conversation_id": conversation, "type": "plan", "message": "계획을 만들어 주세요."}
        with self.script(self.plan_calls(task), test_phase4.answer()):
            old_id = self.send("POST", "/agent/run", **request)["proposal_id"]
        path = "/plan-proposals/" + old_id

        def edit_before_answer(**params):
            self.edit(path, goal, [{**task, "title": "동시 편집"}], [self.slot(task)])
            return test_phase4.answer()

        with self.script(self.plan_calls(task), edit_before_answer):
            error = self.send("POST", "/agent/run", 409, **request, base_proposal_id=old_id)["error"]
        self.assertEqual(error["details"], {"proposal_id": old_id, "reason": "BASE_CHANGED"})
        self.assertEqual(self.send("GET", path)["tasks"][0]["title"], "동시 편집")
        self.assertEqual(self.send("GET", path)["status"], "draft")
