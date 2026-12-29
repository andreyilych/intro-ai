"""
Интеграционные тесты лабораторной №6 через Flask test_client.

Запуск из папки lab6:
    python tests/test_app.py

Тесты используют временную базу SQLite и делают РЕАЛЬНЫЙ запрос к LLM
через OpenCode (нужен установленный и авторизованный CLI `opencode`).
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

LAB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if LAB_DIR not in sys.path:
    sys.path.insert(0, LAB_DIR)

from app import create_app  # noqa: E402
from models import ChatHistory, db  # noqa: E402


class FlaskChatTestCase(unittest.TestCase):
    """Проверяет основные сценарии HTTP-API и сохранение истории в БД."""

    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls._tmpdir.name, "test_site.db")
        cls.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///" + cls.db_path,
            }
        )
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        with cls.app.app_context():
            db.session.remove()
            db.engine.dispose()
        cls._tmpdir.cleanup()

    def test_01_index_returns_html(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.content_type)
        body = response.get_data(as_text=True)
        self.assertIn("AI Чат", body)
        self.assertIn("initial-history", body)

    def test_02_empty_message_returns_400(self):
        for payload in ({"message": ""}, {"message": "   "}, {}, {"message": 123}):
            response = self.client.post("/chat", json=payload)
            self.assertEqual(response.status_code, 400, payload)
            data = response.get_json()
            self.assertIn("error", data)

    def test_03_non_json_returns_400(self):
        response = self.client.post("/chat", data="not json", content_type="text/plain")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_04_chat_real_llm_and_db_save(self):
        response = self.client.post(
            "/chat", json={"message": "Привет! Ответь одним коротким предложением: чем ты можешь помочь?"}
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        data = response.get_json()
        self.assertIn("reply", data)
        self.assertTrue(data["reply"].strip())
        print("\nОтвет LLM:", data["reply"])
        self.assertIsNotNone(data.get("id"))

        with self.app.app_context():
            rows = ChatHistory.query.order_by(ChatHistory.id).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].llm_reply, data["reply"])
            self.assertIsNotNone(rows[0].timestamp)

        # История должна отображаться на главной странице.
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(data["reply"][:20], page.get_data(as_text=True))

    def test_05_delete_history(self):
        response = self.client.delete("/history")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["deleted"], 1)
        with self.app.app_context():
            self.assertEqual(ChatHistory.query.count(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
