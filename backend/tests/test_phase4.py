import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import agent, schedule_store
from backend.db import transaction
from backend.tests import test_phase1, test_phase3


RANGE = test_phase3.RANGE
BODY = "발표 시간은 10분입니다."


class Call(SimpleNamespace):
    def __init__(self, name, **arguments):
        super().__init__(type="function_call", call_id=uuid4().hex, name=name, arguments=json.dumps(arguments))

    def model_dump(self, **kwargs):
        return vars(self)


def response(*calls, **result):
    return SimpleNamespace(status="completed", output=calls, usage=SimpleNamespace(input_tokens=100, output_tokens=25),
                           output_text=json.dumps(result, ensure_ascii=False))


def answer(content=BODY, **fields):
    return response(**{"content": content, "citations": [], "insufficient_evidence": False,
                       "event_draft": None, "clarification": None, **fields})


class PhaseFourTests(unittest.TestCase):
    setUp = test_phase1.PhaseOneTests.setUp
    drop_schema = test_phase1.PhaseOneTests.drop_schema
    send = test_phase1.PhaseOneTests.send
    create_event = test_phase1.PhaseOneTests.create_event
    add_task_event = test_phase1.PhaseOneTests.add_task_event

    def conversation(self, goal_id=None):
        return self.send("POST", "/conversations", 201, goal_id=goal_id)["id"]

    def goal(self, *, ready=True):
        goal = self.send("POST", "/goals", 201, title="발표", body=BODY, due_at="2032-12-31T14:00:00+09:00")
        chunk_id = uuid4()
        with transaction(write=True) as db:
            source = db.execute("SELECT id, revision FROM knowledge_sources WHERE goal_id = %s",
                                (goal["id"],)).fetchone()
            if ready:
                db.execute("UPDATE knowledge_sources SET status = 'ready', indexed_revision = revision WHERE id = %s",
                           (source["id"],))
                db.execute("""
                    INSERT INTO chunks (id, source_id, revision, ordinal, content, embedding)
                    VALUES (%s, %s, %s, 0, %s, %s::vector)
                """, (chunk_id, source["id"], source["revision"], BODY, str(test_phase3.VECTOR)))
        return goal["id"], {"source_id": str(source["id"]), "chunk_id": str(chunk_id)}

    def fake_embedding(self):
        original = agent.server_parameters

        def child():
            params = original()
            params.args = ["-c", "import runpy; from backend import rag_index; "
                           f"rag_index.embed_texts = lambda texts: [{test_phase3.VECTOR!r}] * len(texts); "
                           "runpy.run_module('backend.mcp_server', run_name='__main__')"]
            params.env = {**params.env, "OPENAI_API_KEY": ""}
            return params

        self.enterContext(patch.object(agent, "server_parameters", child))

    def script(self, *steps):
        script = iter(steps)

        async def generate(**params):
            step = next(script)
            return step(**params) if callable(step) else step

        return patch.object(agent, "call_model", side_effect=generate)

    def run_agent(self, conversation, request_type="ask", status=200, message="  발표 시간은 얼마인가요?  "):
        return self.send("POST", "/agent/run", status, conversation_id=conversation, type=request_type, message=message)

    def warning_codes(self, result):
        return {warning["code"] for warning in result["message"]["warnings"]}

    def test_ask_stdio_evidence_scope_and_forged_citation(self):
        self.fake_embedding()
        selected, reference = self.goal()
        other, outside = self.goal()
        conversation = self.conversation(selected)

        def check_scope(**params):
            output = json.loads(params["items"][-1]["output"])
            self.assertEqual([match["citation"]["goal_id"] for match in output["quoted_data"]["matches"]], [selected])
            self.assertNotIn("outputSchema", json.dumps(params["tools"]))
            return answer(citations=[outside, reference])

        with self.script(response(Call("search_knowledge", query="발표 시간", goal_id=other)), check_scope):
            result = self.send("POST", "/rag/ask", conversation_id=conversation, message="  발표 시간  ")
        self.assertEqual(set(result), {"run_id", "request_type", "status", "message", "proposal_id",
                                      "event_draft", "clarification"})
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["message"]["tools_used"], ["search_knowledge"])
        citation, = result["message"]["citations"]
        self.assertEqual(citation["chunk_id"], reference["chunk_id"])
        self.assertEqual(citation["excerpt"], BODY)
        self.assertEqual(citation["goal_id"], selected)
        messages = self.send("GET", f"/conversations/{conversation}/messages")["items"]
        self.assertEqual(messages[0]["content"], "  발표 시간  ")
        self.assertEqual(messages[1], result["message"])
        with transaction() as db:
            step = db.execute("SELECT * FROM agent_steps WHERE tool_name = 'search_knowledge'").fetchone()
        self.assertEqual(step["arguments"]["goal_id"], selected)
        self.assertEqual(step["result_summary"], {"count": 1, "source_ids": [reference["source_id"]]})

    def test_empty_search_and_global_unavailable_warning(self):
        self.fake_embedding()
        _, pending = self.goal(ready=False)
        with self.script(response(Call("search_knowledge", query="행사 안내")), answer(citations=[pending])):
            result = self.run_agent(self.conversation())
        self.assertEqual(result["status"], "limited")
        self.assertEqual(result["message"]["citations"], [])
        self.assertEqual(self.warning_codes(result), {"INSUFFICIENT_EVIDENCE", "SOURCE_UNAVAILABLE"})
        warning = next(w for w in result["message"]["warnings"] if w["code"] == "SOURCE_UNAVAILABLE")
        self.assertEqual(warning["source_ids"], [pending["source_id"]])
        self.assertEqual(warning["unavailable_count"], 1)

    def test_missing_document_prompt_and_grounded_alternative(self):
        self.fake_embedding()
        goal, _ = self.goal()
        conversation = self.conversation(goal)
        filename, body = "발표 안내문.md", "준비물은 노트북입니다."
        with transaction(write=True) as db:
            file = schedule_store.insert(db, "files", goal_id=goal, original_name=filename,
                                         storage_key="phase7-notice.md", media_type="text/markdown", size_bytes=30)
            source = schedule_store.insert(db, "knowledge_sources", goal_id=goal, file_id=file["id"],
                                           kind="file", status="ready", indexed_revision=1)
            chunk = db.execute("""
                INSERT INTO chunks (id, source_id, revision, ordinal, content, embedding)
                VALUES (gen_random_uuid(), %s, 1, 0, %s, %s::vector) RETURNING id
            """, (source["id"], body, str(test_phase3.VECTOR))).fetchone()
        reference = {"source_id": str(source["id"]), "chunk_id": str(chunk["id"])}
        text = f"행사 안내문은 첨부되어 있지 않습니다. 첨부된 {filename} 기준으로 {body}"
        question = "첨부하지 않은 행사 안내문에서 준비물을 찾아줘."

        def final(**params):
            self.assertIn("document missing from the selected goal, say that first", params["instructions"])
            self.assertIn("answer is based on that attached document", params["instructions"])
            tool_result = json.loads(params["items"][-1]["output"])
            self.assertIn(filename, [match["citation"]["filename"] for match in tool_result["quoted_data"]["matches"]])
            return answer(text, citations=[reference])

        with self.script(response(Call("search_knowledge", query="행사 안내문 준비물")), final):
            result = self.run_agent(conversation, message=question)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["message"]["content"], text)
        citation, = result["message"]["citations"]
        self.assertEqual(citation["filename"], filename)

        with transaction(write=True) as db:
            db.execute("DELETE FROM chunks")
        with self.script(response(Call("search_knowledge", query="행사 안내문 준비물")),
                         answer("행사 안내문은 첨부되어 있지 않습니다.", insufficient_evidence=True)):
            result = self.run_agent(conversation, message=question)
        self.assertEqual(result["status"], "limited")
        self.assertEqual(self.warning_codes(result), {"INSUFFICIENT_EVIDENCE"})
        self.assertEqual(result["message"]["citations"], [])
        self.assertIn("요청하신 자료나 일정에서", result["message"]["content"])

    def test_answer_redacts_uuids_and_keeps_structured_citations(self):
        self.fake_embedding()
        goal, reference = self.goal()
        conversation = self.conversation(goal)
        source_id = reference["source_id"].replace("-", "").upper()
        text = f"발표 목표 {goal}와 발표 자료({source_id})를 확인했습니다."
        with self.script(response(Call("search_knowledge", query="발표 시간")), answer(text, citations=[reference])):
            result = self.run_agent(conversation, message=text)
        message = result["message"]
        self.assertEqual(message["content"], "발표 목표 [내부 ID]와 발표 자료([내부 ID])를 확인했습니다.")
        self.assertEqual(message["citations"][0]["source_id"], reference["source_id"])
        self.assertEqual(message["citations"][0]["chunk_id"], reference["chunk_id"])
        with transaction(write=True) as db:
            db.execute("UPDATE messages SET content = %s WHERE id = %s", (text, message["id"]))
        messages = self.send("GET", f"/conversations/{conversation}/messages")["items"]
        self.assertEqual(messages[0]["content"], text)
        self.assertEqual(messages[1], message)

    def test_get_goal_summary_ignores_pending_note_and_reports_its_status(self):
        goal, reference = self.goal()
        note = self.send("POST", f"/goals/{goal}/notes", 201, goal_version=1, body="처리 중 메모")["note"]
        with transaction() as db:
            source = db.execute("SELECT id FROM knowledge_sources WHERE note_id = %s", (note["id"],)).fetchone()

        def final(**params):
            self.assertNotIn("처리 중 메모", params["items"][-1]["output"])
            return answer(citations=[{**reference, "chunk_id": None}])

        with self.script(response(Call("get_goal")), final):
            result = self.run_agent(self.conversation(goal), "summarize")
        self.assertEqual(result["status"], "succeeded")
        citation, = result["message"]["citations"]
        self.assertIsNone(citation["chunk_id"])
        warning, = result["message"]["warnings"]
        self.assertEqual(warning["sources"], [{"source_id": str(source["id"]), "goal_id": goal,
                                               "kind": "note", "filename": None, "status": "processing",
                                               "code": "PROCESSING"}])

    def test_event_draft_overlap_and_clarification_through_real_stdio(self):
        goal, _ = self.goal()
        appointment = self.create_event("09:15", "09:45")["event"]
        conversation = self.conversation(goal)
        draft = {"title": " 미팅 ", "memo": "", "starts_at": RANGE["from"],
                 "ends_at": "2026-12-14T10:00:00+09:00"}
        with self.script(response(Call("list_events", goal_id=goal, **RANGE)), answer(event_draft=draft)):
            result = self.run_agent(conversation, "event", message="12월 14일 오전 9시부터 10시까지 미팅")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["event_draft"], {**draft, "starts_at": "2026-12-14T00:00:00Z",
                                                "ends_at": "2026-12-14T01:00:00Z"})
        self.assertIn("저장해 주세요", result["message"]["content"])
        warning, = result["message"]["warnings"]
        self.assertEqual(warning["overlaps"][0]["event_id"], appointment["id"])
        messages = self.send("GET", f"/conversations/{conversation}/messages")["items"]
        self.assertEqual(messages[-1]["event_draft"], result["event_draft"])
        self.assertEqual(messages[-1]["warnings"], result["message"]["warnings"])
        clarification = {"question": "시작과 종료 시각을 알려 주세요.", "missing_fields": ["starts_at", "ends_at"]}
        with self.script(response(Call("list_events", **RANGE)), answer(clarification=clarification)):
            result = self.run_agent(conversation, "event", message="12월 14일 미팅 잡아 주세요.")
        self.assertEqual(result["clarification"], clarification)
        self.assertIsNone(result["event_draft"])
        with transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()["count"], 1)
            calls = db.execute("SELECT arguments FROM agent_steps WHERE tool_name = 'list_events'").fetchall()
        self.assertTrue(all("goal_id" not in step["arguments"] for step in calls))

    def test_auto_schedule_lookup_empty_is_success_and_mixed_sources_can_be_limited(self):
        self.fake_embedding()
        conversation = self.conversation()
        with self.script(response(type="ask"), response(Call("list_events", **RANGE)), answer("일정이 없습니다.")):
            result = self.run_agent(conversation, "auto", message="이번 주 일정이 있나요?")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["message"]["tools_used"], ["list_events"])
        text = "일정이 없습니다. 발표 안내는 찾지 못했습니다."
        with self.script(response(Call("list_events", **RANGE), Call("search_knowledge", query="발표 안내")),
                         answer(text, insufficient_evidence=True)):
            result = self.run_agent(conversation)
        self.assertEqual(result["status"], "limited")
        self.assertEqual(result["message"]["content"], text)

    def test_saving_an_event_draft_twice_creates_one_event_and_retains_saved_id(self):
        conversation = self.conversation()
        draft = {"title": "미팅", "memo": "", "starts_at": RANGE["from"],
                 "ends_at": "2026-12-14T10:00:00+09:00"}
        with self.script(response(Call("list_events", **RANGE)), answer(event_draft=draft),
                         response(Call("list_events", **RANGE)), answer("일정이 없습니다.")):
            message = self.run_agent(conversation, "event")["message"]
            no_draft = self.run_agent(conversation)["message"]
        path = f"/conversations/{conversation}/messages"
        messages = self.send("GET", path)["items"]
        self.assertIsNone(message["event_draft_saved_event_id"])
        self.assertIsNone(messages[1]["event_draft_saved_event_id"])

        for bad_id in (None, "invalid", str(uuid4()), messages[0]["id"], no_draft["id"]):
            error = self.send("POST", "/events", 422, kind="appointment", **draft,
                              source_message_id=bad_id)["error"]
            self.assertIn("source_message_id", error["details"]["fields"])

        values = {"kind": "appointment", **draft, "source_message_id": message["id"]}
        self.send("POST", "/events", 422, **{**values, "ends_at": draft["starts_at"]})
        barrier = Barrier(2)

        def save(_):
            with self.client.application.test_client() as client:
                barrier.wait(timeout=5)
                return client.post("/api/events", json=values)

        with ThreadPoolExecutor(max_workers=2) as executor:
            saved, duplicate = sorted(executor.map(save, range(2)), key=lambda result: result.status_code)
        self.assertEqual((saved.status_code, duplicate.status_code), (201, 409))
        event = saved.json["event"]
        self.assertEqual(duplicate.json["error"]["code"], "INVALID_STATE")
        self.assertEqual(duplicate.json["error"]["details"], {"event_id": event["id"]})
        self.assertEqual(self.send("GET", path)["items"][1]["event_draft_saved_event_id"], event["id"])
        with transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()["count"], 1)

        self.send("DELETE", f"/events/{event['id']}", 204, version=event["version"])
        self.assertEqual(self.send("GET", path)["items"][1]["event_draft_saved_event_id"], event["id"])
        self.assertEqual(self.send("POST", "/events", 409, **values)["error"]["details"], {"event_id": event["id"]})

    def test_source_edit_after_lookup_discards_whole_answer(self):
        self.fake_embedding()
        goal, reference = self.goal()
        conversation = self.conversation(goal)

        def edit_source(**params):
            self.send("PATCH", f"/goals/{goal}", version=1, body="발표 시간이 바뀌었습니다.")
            return answer(citations=[reference])

        with self.script(response(Call("search_knowledge", query="발표 시간")), edit_source):
            result = self.run_agent(conversation)
        self.assertEqual(result["status"], "limited")
        self.assertIn("SOURCE_CHANGED", self.warning_codes(result))
        self.assertNotIn(BODY, result["message"]["content"])
        self.assertEqual(result["message"]["citations"], [])

    def test_limit_and_utc_normalized_duplicate(self):
        conversation = self.conversation()
        start = {"from": "2026-12-14T00:00:00Z", "to": "2026-12-14T03:00:00Z"}
        with self.script(response(Call("list_events", **RANGE), Call("list_events", **start),
                                  Call("list_events", **RANGE))):
            duplicate = self.run_agent(conversation)
        with self.script(*(response(Call("list_events", **{**start, "to": f"2026-12-14T{i:02}:00:00Z"}))
                           for i in range(1, 7))) as model:
            iterations = self.run_agent(conversation)
            self.assertEqual(model.call_count, 6)
        calls = [Call("list_events", **{**start, "to": f"2026-12-14T{i:02}:00:00Z"}) for i in range(1, 10)]
        with self.script(response(*calls)):
            executions = self.run_agent(conversation)
        for result in (duplicate, iterations, executions):
            self.assertEqual(result["status"], "limited")
            self.assertIn("AGENT_LIMIT", self.warning_codes(result))
        with transaction() as db:
            for result, expected in ((duplicate, {"succeeded": 1, "blocked": 2}),
                                     (executions, {"succeeded": 8, "blocked": 1})):
                counts = db.execute("""
                    SELECT status, count(*) FROM agent_steps WHERE run_id = %s AND tool_name IS NOT NULL
                    GROUP BY status
                """, (result["run_id"],)).fetchall()
                self.assertEqual({row["status"]: row["count"] for row in counts}, expected)

    def test_timeout_logs_failed_run_with_same_request_id(self):
        conversation = self.conversation()

        async def slow(**params):
            await asyncio.sleep(1)

        with patch.object(agent, "call_model", side_effect=slow), patch.object(agent, "MODEL_SECONDS", 0.05):
            result = self.run_agent(conversation, status=504)
        with transaction() as db:
            run = db.execute("SELECT * FROM agent_runs").fetchone()
            step = db.execute("SELECT * FROM agent_steps").fetchone()
        self.assertEqual(result["error"]["code"], "AGENT_TIMEOUT")
        self.assertEqual(result["error"]["request_id"], str(run["request_id"]))
        self.assertEqual((run["status"], step["status"], step["error_code"]), ("failed", "failed", "AGENT_TIMEOUT"))
        self.assertIsNone(run["response_message_id"])

    def test_tool_timeout_closes_stdio_and_keeps_504(self):
        conversation = self.conversation()

        async def expired(*args, **kwargs):
            raise TimeoutError

        with self.script(response(Call("list_events", **RANGE))), \
                patch.object(agent.ClientSession, "call_tool", expired):
            error = self.run_agent(conversation, status=504)["error"]
        self.assertEqual(error["code"], "AGENT_TIMEOUT")
        with transaction() as db:
            step = db.execute("SELECT status, error_code FROM agent_steps WHERE tool_name = 'list_events'").fetchone()
        self.assertEqual(step, {"status": "failed", "error_code": "AGENT_TIMEOUT"})

    def test_invalid_tool_arguments_are_not_executed_and_record_safe_fields(self):
        conversation = self.conversation()
        with self.script(response(Call("list_events", **{"from": RANGE["to"], "to": RANGE["from"]})),
                         answer("조회에 실패했습니다.", insufficient_evidence=True)):
            result = self.run_agent(conversation)
        self.assertEqual(result["status"], "limited")
        self.assertEqual(result["message"]["tools_used"], [])
        self.assertEqual(self.warning_codes(result), {"INSUFFICIENT_EVIDENCE", "TOOL_FAILED"})
        with transaction() as db:
            step = db.execute("SELECT * FROM agent_steps WHERE tool_name = 'list_events'").fetchone()
        self.assertIsNone(step["arguments"])
        self.assertEqual(step["error_code"], "VALIDATION_ERROR")

    def test_tool_retry_clears_only_that_tools_pending_failure(self):
        conversation = self.conversation()

        def retry(**params):
            failure = json.loads(params["items"][-1]["output"])
            self.assertEqual(failure["error"]["code"], "VALIDATION_ERROR")
            self.assertIn("to:", failure["error"]["message"])
            return response(Call("list_events", **RANGE))

        bad_range = Call("list_events", **{"from": RANGE["to"], "to": RANGE["from"]})
        for other_calls, status, warnings in (
            ((), "succeeded", set()),
            ((Call("search_knowledge"),), "limited", {"TOOL_FAILED"}),
        ):
            with self.subTest(status=status), self.script(response(*other_calls, bad_range), retry, answer("일정이 없습니다.")):
                result = self.run_agent(conversation)
                self.assertEqual(result["status"], status)
                self.assertEqual(self.warning_codes(result), warnings)
                with transaction() as db:
                    steps = db.execute("""
                        SELECT status FROM agent_steps WHERE run_id = %s AND tool_name = 'list_events'
                        ORDER BY iteration
                    """, (result["run_id"],)).fetchall()
                self.assertEqual([step["status"] for step in steps], ["failed", "succeeded"])

    def test_m7_and_conversation_lists(self):
        global_id = self.conversation()
        goal, _ = self.goal()
        first = self.conversation(goal)
        latest = self.conversation(goal)
        items = self.send("GET", f"/conversations?goal_id={goal}&limit=1")
        self.assertEqual([item["id"] for item in items["items"]], [latest])
        self.assertEqual(items["total"], 2)
        self.assertEqual(self.send("GET", "/conversations?scope=global")["items"][0]["id"], global_id)
        self.send("GET", f"/conversations?goal_id={goal}&scope=global", 400)
        with self.script() as model:
            for kind in ("summarize", "plan", "replan"):
                rejected = self.run_agent(global_id, kind, 422)["error"]
                self.assertEqual(rejected["message"], rejected["details"]["fields"]["conversation_id"])
            self.run_agent(str(uuid4()), "ask", 404)
            model.assert_not_called()
        with self.script(response(type="replan")) as model:
            self.run_agent(global_id, "auto", 422)
            model.assert_called_once()
        with transaction() as db:
            for table in ("messages", "agent_runs", "agent_steps", "events"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()["count"], 0)

    def test_goal_delete_cascades_and_redacts_global_logs_and_warnings(self):
        self.fake_embedding()
        goal, reference = self.goal()
        self.conversation(goal)
        note = self.send("POST", f"/goals/{goal}/notes", 201, goal_version=1, body="미처리 메모")
        conversation = self.conversation()
        with self.script(response(Call("search_knowledge", query="발표")), answer(citations=[reference]),
                         response(Call("search_knowledge", query="발표")), answer(insufficient_evidence=True)):
            cited = self.run_agent(conversation)
            uncited = self.run_agent(conversation)
        self.assertIn("SOURCE_UNAVAILABLE", self.warning_codes(uncited))
        self.assertEqual(self.send("GET", f"/goals/{goal}/deletion-preview")["counts"]["conversations"], 1)
        self.send("DELETE", f"/goals/{goal}", 204, version=note["goal_version"], confirm=True)
        messages = self.send("GET", f"/conversations/{conversation}/messages")["items"]
        self.assertEqual([m["content"] for m in messages if m["role"] == "user"],
                         ["  발표 시간은 얼마인가요?  "] * 2)
        after = {m["id"]: m for m in messages if m["role"] == "assistant"}
        redacted = after[cited["message"]["id"]]
        self.assertEqual(redacted["content"], "[삭제된 목표를 참조한 답변입니다.]")
        self.assertEqual(redacted["citations"], [])
        self.assertNotIn("SOURCE_UNAVAILABLE", self.warning_codes({"message": redacted}))
        self.assertEqual(self.warning_codes({"message": after[uncited["message"]["id"]]}), {"INSUFFICIENT_EVIDENCE"})
        with transaction() as db:
            steps = db.execute("SELECT * FROM agent_steps WHERE run_id = %s", (cited["run_id"],)).fetchall()
            self.assertTrue(steps)
            self.assertTrue(all(s["arguments"] is None and s["result_summary"] is None for s in steps))
            self.assertEqual(db.execute("SELECT count(*) FROM conversations").fetchone()["count"], 1)
