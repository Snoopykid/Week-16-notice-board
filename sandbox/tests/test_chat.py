import unittest
from unittest.mock import patch

from backend.app import app


class SandboxChatRouteTest(unittest.TestCase):
    def post(self, body):
        return app.test_client().post("/api/sandbox/chat", json=body)

    def test_rejects_bad_message_or_mode_before_calling_models(self):
        with patch("sandbox.experiments.chat") as chat:
            for body in ({"message": " ", "mode": "baseline"}, {"message": "x" * 2001, "mode": "baseline"},
                         {"message": "질문", "mode": "unknown"}, ["질문"]):
                self.assertEqual(self.post(body).status_code, 422, body)
            chat.assert_not_called()

    def test_passes_trimmed_message_and_mode(self):
        with patch("sandbox.experiments.chat", return_value={"ok": True}) as chat:
            self.assertEqual(self.post({"message": " 질문 ", "mode": "no_rag"}).status_code, 200)
        chat.assert_called_once_with("질문", "no_rag")


if __name__ == "__main__":
    unittest.main()
