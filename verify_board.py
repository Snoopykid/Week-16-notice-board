"""MongoDB를 사용하되 실제 게시판에 쓰지 않는 회귀 검사. Gemini 호출은 대체한다."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import app
from rag import split_into_chunks


class BoardTests(unittest.TestCase):
    def setUp(self):
        name = "jungle_verify_" + uuid4().hex
        self.db = app.client[name]
        self.addCleanup(app.client.drop_database, name)
        posts = patch.object(app, "posts", self.db.posts)
        posts.start()
        self.addCleanup(posts.stop)
        self.http = app.app.test_client()
        key = patch.dict("os.environ", GEMINI_API_KEY="offline-test")
        key.start()
        self.addCleanup(key.stop)
        fake = patch("app.genai.Client")
        self.embed = fake.start().return_value.__enter__.return_value.models.embed_content
        self.embed.return_value = SimpleNamespace(embeddings=[SimpleNamespace(values=[1., 0.])])
        self.addCleanup(fake.stop)

    def create(self, body="테스트 본문"):
        res = self.http.post("/api/posts", json=dict(title="테스트", body=body, tags=["검사"]))
        self.assertEqual(res.status_code, 201)
        return res.json

    def test_index_and_comment(self):
        post = self.create()
        self.assertTrue(post["indexed"])
        url = "/api/posts/" + post["id"]
        self.assertEqual(len(self.http.get("/api/posts").json), 1)
        res = self.http.post(url + "/comments", json={"body": "색인 갱신"})
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.json["indexed"])
        self.assertIn("색인 갱신", self.db.rag_chunks.find_one()["text"])
        self.assertEqual(len(self.http.get(url).json["comments"]), 1)
        self.assertTrue(app.refresh_index(post["id"]))
        self.assertEqual(self.embed.call_count, 2)

    def test_long_text(self):
        for text in ["가"*1500, "문장입니다. "*120, "한 줄\r\n\r\n"+"나"*350]:
            chunks = split_into_chunks(text)
            self.assertTrue(all(0 < len(c) <= 300 for c in chunks))
            self.assertEqual("".join(text.split()), "".join("".join(chunks).split()))
        post = self.create("긴"*1500)
        self.assertGreater(self.db.rag_chunks.count_documents({}), 4)
        self.db.posts.update_one({"id": post["id"]}, {"$set": {"body": "짧은 글"}})
        self.assertTrue(app.refresh_index(post["id"]))
        self.assertEqual(self.db.rag_chunks.count_documents({}), 1)

    def test_index_failure_preserves_data(self):
        post = self.create()
        old = self.db.rag_chunks.find_one()
        self.embed.side_effect = TimeoutError()
        url = "/api/posts/" + post["id"]
        res = self.http.post(url + "/comments", json={"body": "보존"})
        self.assertFalse(res.json["indexed"])
        self.assertEqual(self.http.get(url).json["comments"][0]["body"], "보존")
        self.assertEqual(old, self.db.rag_chunks.find_one())
        self.assertFalse(self.create()["indexed"])
        self.assertEqual(self.db.posts.count_documents({}), 2)

    def test_validation(self):
        for path in ["posts", "posts/x/comments", "rag/ask", "agent/run", "agent/check-draft", "posts/suggest-tags"]:
            self.assertEqual(self.http.post("/api/"+path, json={}).status_code, 400)
        self.assertEqual(self.http.get("/api/posts/missing").status_code, 404)
        self.assertEqual(self.http.get("/api/posts/activity?start=2026-12-02&end=2026-12-01").status_code, 400)

    def test_dates(self):
        from agent import is_topic_report, week_period
        for text in ["이번 주 많이 나온 주제를 알려줘", "이번주 많이 나온 주제를 알려줘."]:
            self.assertTrue(is_topic_report(text))
        self.assertFalse(is_topic_report("이번 주 BFS에 대해 알려줘"))
        self.assertEqual(week_period("2026년 8월~9월 사이", "", ""), ("2026-08-01", "2026-09-30"))
        self.assertEqual(week_period("2024년 2월", "", "")[1], "2024-02-29")


if __name__ == "__main__":
    unittest.main(verbosity=2)
