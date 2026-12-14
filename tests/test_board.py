"""Integration checks against the configured local PostgreSQL database."""
import unittest
from app import app, db

class BoardTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.created = []

    def tearDown(self):
        with db() as conn:
            for post_id in self.created:
                conn.execute("DELETE FROM posts WHERE id=%s", (post_id,))

    def test_listing_and_validation(self):
        first = self.client.get("/api/posts?page=1").get_json()
        self.assertEqual(len(first["items"]), 20)
        self.assertTrue(first["has_more"])
        self.assertGreaterEqual(len(self.client.get("/api/posts?page=2").get_json()["items"]), 10)
        self.assertEqual(self.client.get("/api/posts?page=0").status_code, 400)
        self.assertEqual(self.client.get("/api/posts/99999999").status_code, 404)
        self.assertEqual(self.client.post("/api/posts", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/posts/99999999/comments", json={"author":"x","body":"x"}).status_code, 404)

    def test_post_comment_search_and_tags(self):
        result = self.client.post("/api/posts", json={"title":"Unique board test 1729", "body":"<script>alert(1)</script>", "author":"tester", "tags":[" AI ", "ai"]})
        self.assertEqual(result.status_code, 201)
        post_id = result.get_json()["id"]
        self.created.append(post_id)
        post = self.client.get(f"/api/posts/{post_id}").get_json()
        self.assertEqual(post["tags"], ["ai"])
        self.assertEqual(post["body"], "<script>alert(1)</script>")
        self.assertEqual(self.client.post(f"/api/posts/{post_id}/comments", json={"author":"tester","body":"댓글"}).status_code, 201)
        self.assertEqual(len(self.client.get(f"/api/posts/{post_id}").get_json()["comments"]), 1)
        found = self.client.get("/api/posts?q=Unique%20board%20test%201729&tag=ai").get_json()
        self.assertEqual([p["id"] for p in found["items"]], [post_id])

if __name__ == "__main__":
    unittest.main()
