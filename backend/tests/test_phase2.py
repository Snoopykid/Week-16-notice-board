import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from openai import RateLimitError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend import file_store, rag_index
from backend.app import app
from backend.db import ROOT, transaction
from backend.migrate import migrate
from backend.rag_search import search_knowledge
from backend.seed import load_attachments, load_seed
from backend.tests import test_phase1
from backend.validation import ApiError


ALIGNED = [1.0, 0.0] + [0.0] * 1534
ORTHOGONAL = [0.0, 1.0] + [0.0] * 1534


def pdf_bytes(*texts):
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=200, height=200)
        if not text:
            continue
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        contents = DecodedStreamObject()
        contents.set_data(f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode("ascii"))
        page.replace_contents(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class IndexUnitTests(unittest.TestCase):
    def test_openai_log_keeps_only_safe_error_metadata(self):
        response = Mock(status_code=429, history=[], next_request=None, headers={})
        response.request.headers = {}
        key = "test_only_key"
        for supplied_code, logged_code in [
            ("credit_balance_exhausted", "credit_balance_exhausted"),
            (key, "-"),
            ("bad_code\nprivate_text", "-"),
        ]:
            error = RateLimitError("private SDK message", response=response,
                                   body={"code": supplied_code, "message": "private response content"})
            with patch.dict(os.environ, {"OPENAI_API_KEY": key}), patch.object(rag_index, "OpenAI") as client:
                client.return_value.__enter__.return_value.embeddings.create.side_effect = error
                with self.assertLogs(rag_index.logger, "WARNING") as captured:
                    with self.assertRaises(ApiError) as raised:
                        rag_index.embed_texts(["private input text"])
            self.assertEqual(captured.output, [
                f"WARNING:backend.rag_index:OpenAI embedding failed (RateLimitError 429 {logged_code})",
            ])
            self.assertEqual(raised.exception.code, "MODEL_ERROR")
            self.assertEqual(str(raised.exception), "임베딩을 생성할 수 없습니다.")

    def test_unicode_paragraph_boundary_overlap_and_progress(self):
        first = "가😀" * 450 + "\r\n\r\n"
        text = first + "다" * 1400
        chunks = list(rag_index.split_text(text))
        self.assertEqual(chunks[0], first)
        self.assertEqual([len(chunk) for chunk in chunks], [904, 1000, 700])
        self.assertTrue(all(left[-150:] == right[:150] for left, right in zip(chunks, chunks[1:])))
        self.assertEqual(chunks[0] + "".join(chunk[150:] for chunk in chunks[1:]), text)
        self.assertEqual(list(rag_index.split_text("가" * 1000)), ["가" * 1000])

    def test_pdf_keeps_original_page_numbers_with_an_empty_middle_page(self):
        raw = pdf_bytes("First page", "", "Third page")
        with patch.object(file_store, "open_original", return_value=io.BytesIO(raw)):
            pages = rag_index.extract_file({"storage_key": "test", "media_type": "application/pdf"})
        self.assertEqual([(page["page"], page["text"].strip()) for page in pages],
                         [(1, "First page"), (2, ""), (3, "Third page")])


class PhaseTwoTests(unittest.TestCase):
    drop_schema = test_phase1.PhaseOneTests.drop_schema
    send = test_phase1.PhaseOneTests.send

    def setUp(self):
        test_phase1.PhaseOneTests.setUp(self)
        temp = self.enterContext(TemporaryDirectory())
        self.upload_root = Path(temp).resolve()
        self.enterContext(patch.object(file_store, "UPLOAD_ROOT", self.upload_root))
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": ""}))

    def create_goal(self, title="발표 준비", **fields):
        goal = self.send("POST", "/goals", 201, title=title, due_at="2032-12-31T14:00:00+09:00", **fields)
        return f"/goals/{goal['id']}", goal["id"]

    def upload(self, path, raw, name, version=1, status=201):
        response = self.client.post("/api" + path + "/files", data={
            "file": (io.BytesIO(raw), name), "goal_version": str(version),
        })
        response.request.input_stream.close()
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        return response.json

    def test_bulk_retry_updates_only_failed_sources_in_the_requested_scope(self):
        path, goal_id = self.create_goal()
        other_path, other_id = self.create_goal(title="다른 목표")
        failed_note = self.send("POST", path + "/notes", 201, goal_version=1, body="실패한 메모")["note"]
        self.send("POST", path + "/notes", 201, goal_version=2, body="처리 중인 메모")
        with transaction(write=True) as db:
            db.execute("""
                UPDATE knowledge_sources SET status = 'ready', indexed_revision = revision
                WHERE goal_id = %s AND kind = 'goal'
            """, (goal_id,))
            db.execute("""
                UPDATE knowledge_sources SET status = 'failed', revision = 7, indexed_revision = 2,
                    failure_code = 'MODEL_ERROR', failure_message = '테스트 오류'
                WHERE note_id = %s OR goal_id = %s
            """, (failed_note["id"], other_id))

        def run_retry(*arguments):
            with patch("sys.argv", ["backend.rag_index", "--retry-failed", *arguments]), redirect_stdout(io.StringIO()) as output:
                rag_index.main()
            return output.getvalue().strip()

        def sources_by_id(goal_path):
            return {source["id"]: source for source in self.send("GET", goal_path)["sources"]}

        before = sources_by_id(path)
        other_before = sources_by_id(other_path)
        self.assertEqual(run_retry("--goal-id", goal_id), "실패 자료 1개를 다시 처리하도록 등록했습니다.")
        after = sources_by_id(path)
        for source_id, source in before.items():
            if source["status"] == "failed":
                source = {**source, "status": "processing", "revision": 8, "failure": None}
            self.assertEqual(after[source_id], source)
        self.assertEqual(sources_by_id(other_path), other_before)

        self.assertEqual(run_retry(), "실패 자료 1개를 다시 처리하도록 등록했습니다.")
        other, = sources_by_id(other_path).values()
        self.assertEqual((other["status"], other["revision"]), ("processing", 8))
        self.assertEqual(sources_by_id(path), after)
        self.assertEqual(run_retry(), "실패 자료 0개를 다시 처리하도록 등록했습니다.")

    def test_late_revision_is_discarded_and_deadline_change_keeps_revision(self):
        path, goal_id = self.create_goal()
        self.send("PATCH", path, version=1, due_at="2033-01-01T14:00:00+09:00")
        self.assertEqual(self.send("GET", path)["sources"][0]["revision"], 1)

        def update_during_embedding(texts):
            self.assertIn("발표 준비", texts[0])
            self.send("PATCH", path, version=2, title="새 제목")
            return [ALIGNED] * len(texts)

        with patch.object(rag_index, "embed_texts", side_effect=update_during_embedding):
            self.assertTrue(rag_index.index_next())
        source, = self.send("GET", path)["sources"]
        self.assertEqual((source["status"], source["revision"], source["indexed_revision"]),
                         ("processing", 2, None))
        self.assertEqual(self.send("GET", path + "/deletion-preview")["counts"]["chunks"], 0)
        with patch.object(rag_index, "embed_texts", side_effect=lambda texts: [ALIGNED] * len(texts)):
            self.assertTrue(rag_index.index_next())
            self.assertFalse(rag_index.index_next())
            result = search_knowledge("질문", goal_id=goal_id)
        self.assertIn("새 제목", result["matches"][0]["content"])
        self.assertNotIn("발표 준비", result["matches"][0]["content"])

    def test_search_scope_revision_threshold_and_ties(self):
        path, selected = self.create_goal(body="가" * 6200, tags=["발표"])
        _, other = self.create_goal(title="다른 목표", tags=["다른"])
        with transaction(write=True) as db:
            db.execute("UPDATE goals SET created_at = '2026-12-12T00:00:00Z' WHERE id = %s", (selected,))
            db.execute("UPDATE goals SET created_at = '2026-12-13T00:00:00Z' WHERE id = %s", (other,))
        with patch.object(rag_index, "embed_texts", side_effect=lambda texts: [ALIGNED] * len(texts)):
            while rag_index.index_next():
                pass
            self.send("POST", path + "/notes", 201, goal_version=1, body="처리 중인 메모")
            result = search_knowledge("질문", goal_id=selected)
            filtered = search_knowledge("질문", tags=["발표", "다른"],
                                        created_from="2026-12-12T00:00:00Z", created_to="2026-12-13T00:00:00Z")
            tag_only = search_knowledge("질문", tags=["다른"])
            self.send("PATCH", path, version=2, tags=["발표", "변경"])
            stale = search_knowledge("질문", goal_id=selected)
        matches = result["matches"]
        self.assertEqual(len(matches), 5)
        self.assertEqual(matches, filtered["matches"])
        self.assertEqual({match["citation"]["goal_id"] for match in matches}, {selected})
        self.assertEqual({match["citation"]["goal_id"] for match in tag_only["matches"]}, {other})
        self.assertEqual([match["chunk_id"] for match in matches], sorted(match["chunk_id"] for match in matches))
        self.assertEqual(set(matches[0]["citation"]), {
            "source_id", "chunk_id", "kind", "goal_id", "goal_title", "note_id", "file_id", "filename", "page", "excerpt",
        })
        self.assertEqual(matches[0]["citation"]["excerpt"], matches[0]["content"][:300])
        self.assertEqual(result["unavailable_count"], 1)
        self.assertEqual(result["unavailable_sources"][0]["status"], "processing")
        self.assertEqual(stale["unavailable_count"], 2)
        self.assertEqual(stale["matches"], [])
        with patch.object(rag_index, "embed_texts", return_value=[ORTHOGONAL]):
            low_score = search_knowledge("질문", goal_id=other)
        self.assertEqual(low_score["matches"], [])
        self.assertFalse(low_score["evidence"]["sufficient"])
        self.assertEqual(low_score["unavailable_count"], 0)

    def test_missing_key_is_safe_and_retry_requires_failed_status(self):
        path, goal_id = self.create_goal()
        self.send("POST", path + "/notes", 201, goal_version=1, body="실패한 메모")
        while rag_index.index_next():
            pass
        sources = self.send("GET", path)["sources"]
        for source in sources:
            self.assertEqual((source["status"], source["failure"]["code"]), ("failed", "MODEL_ERROR"))
        with patch.object(rag_index, "embed_texts", return_value=[ALIGNED]):
            result = search_knowledge("질문", goal_id=goal_id)
        self.assertEqual(result["matches"], [])
        self.assertEqual({warning["code"] for warning in result["unavailable_sources"]}, {"MODEL_ERROR"})
        retry_path = f"/api{path}/sources/{sources[0]['id']}/retry"
        response = self.client.post(retry_path, json={})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json, {"source_id": sources[0]["id"], "status": "processing", "revision": 2})
        response = self.client.post(retry_path, json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["error"]["code"], "INVALID_STATE")
        self.assertEqual(response.json["error"]["details"], {"source_id": sources[0]["id"], "status": "processing"})
        self.assertEqual(self.send("GET", path)["version"], 2)

    def test_rejects_invalid_format_and_size_without_registering_files(self):
        path, _ = self.create_goal()
        cases = [
            (b"text", "invalid.exe", 415, "UNSUPPORTED_FILE_TYPE"),
            (b"%PDF-1.7\nshort", "invalid.pdf", 415, "UNSUPPORTED_FILE_TYPE"),
            (b"%PDF-1.7\nshort", "renamed.md", 415, "UNSUPPORTED_FILE_TYPE"),
            (b"\x00\x81", "invalid.txt", 415, "UNSUPPORTED_ENCODING"),
            (b"x" * (file_store.MAX_FILE_SIZE + 1), "large.txt", 413, "FILE_TOO_LARGE"),
            (b"x" * (file_store.MAX_FILE_SIZE + 1024 * 1024), "large.txt", 413, "REQUEST_TOO_LARGE"),
            (pdf_bytes(*[""] * 201), "too-many.pdf", 413, "FILE_TOO_LARGE"),
        ]
        for raw, name, status, code in cases:
            with self.subTest(code=code, name=name):
                self.assertEqual(self.upload(path, raw, name, status=status)["error"]["code"], code)
        self.assertEqual(self.send("GET", path)["files"], [])
        self.assertEqual(list(self.upload_root.iterdir()), [])

    def test_pdf_matches_upload_download_delete_and_goal_cleanup(self):
        path, goal_id = self.create_goal()
        raw = pdf_bytes("First evidence", "", "Third evidence")
        uploaded = self.upload(path, raw, "발표안내.PDF")
        file = uploaded["file"]
        self.assertEqual((file["status"], uploaded["goal_version"]), ("processing", 2))
        file_path = f"{path}/files/{file['id']}"
        detailed = self.send("GET", path)
        self.assertEqual(detailed["files"], [file])
        file_source = next(source for source in detailed["sources"] if source["id"] == file["source_id"])
        self.assertEqual(file_source, {
            "id": file["source_id"], "kind": "file", "note_id": None, "file_id": file["id"],
            "status": "processing", "failure": None, "revision": 1, "indexed_revision": None,
        })
        response = self.client.get("/api" + file_path + "/content", buffered=True)
        self.assertEqual(response.data, raw)
        self.assertIn("filename*=UTF-8''", response.headers["Content-Disposition"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

        def embed(texts):
            return [ALIGNED if "evidence" in text or text == "질문" else ORTHOGONAL for text in texts]

        with patch.object(rag_index, "embed_texts", side_effect=embed):
            while rag_index.index_next():
                pass
            result = search_knowledge("질문", goal_id=goal_id)
            self.assertEqual({match["citation"]["page"] for match in result["matches"]}, {1, 3})
            self.assertTrue(all(match["citation"]["filename"] == file["original_name"] for match in result["matches"]))
            self.assertEqual(self.send("GET", file_path)["status"], "ready")
            preview = self.send("GET", path + "/deletion-preview")
            self.assertEqual((preview["counts"]["files"], preview["counts"]["chunks"]), (1, 3))
            self.send("DELETE", file_path, 204, goal_version=2)
            self.send("GET", file_path + "/content", 404)
            self.assertEqual(search_knowledge("질문", goal_id=goal_id)["matches"], [])
        self.assertEqual(len(list(self.upload_root.iterdir())), 1)
        with patch.object(Path, "unlink", side_effect=PermissionError):
            file_store.purge_deletions()
        with transaction() as db:
            queued = db.execute("SELECT attempts, last_error FROM file_deletions").fetchone()
        self.assertEqual(queued, {"attempts": 1, "last_error": "UNLINK_FAILED"})
        file_store.purge_deletions()
        self.assertEqual(list(self.upload_root.iterdir()), [])
        self.upload(path, b"new file", "새자료.txt", version=3)
        self.send("DELETE", path, 409, version=3, confirm=True)
        self.assertEqual(len(list(self.upload_root.iterdir())), 1)
        self.send("DELETE", path, 204, version=4, confirm=True)
        file_store.purge_deletions()
        self.assertEqual(list(self.upload_root.iterdir()), [])

    def test_seed_attachments_are_repeatable(self):
        seed_path = ROOT / "seed/seed.json"
        self.assertEqual(load_seed(seed_path), (32, 20, 20))
        self.assertEqual(load_attachments(seed_path), (4, 0))
        self.assertEqual(load_attachments(seed_path), (0, 4))
        migrate()
        with transaction() as db:
            counts = db.execute("SELECT kind, count(*) AS count FROM knowledge_sources GROUP BY kind")
            self.assertEqual({row["kind"]: row["count"] for row in counts}, {"goal": 32, "note": 20, "file": 4})
        self.assertEqual(len(list(self.upload_root.iterdir())), 4)
