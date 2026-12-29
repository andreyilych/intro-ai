"""
Flask-приложение лабораторной работы №6: чат с языковой моделью.

Контроллер (MVC):
    * ``GET  /``        — страница чата с историей из БД;
    * ``POST /chat``    — принять сообщение, вызвать LLM, сохранить пару
                          «вопрос — ответ» в SQLite и вернуть JSON;
    * ``DELETE /history`` — очистить историю чата;
    * ``GET  /health``  — проверка состояния сервиса.

Запуск:
    python app.py
Приложение слушает http://127.0.0.1:5000.
"""
from __future__ import annotations

import logging
import os

from flask import Flask, jsonify, render_template, request
from sqlalchemy.exc import SQLAlchemyError

from models import (
    ChatHistory,
    LLMError,
    chat_with_llm,
    db,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MAX_MESSAGE_LENGTH = int(os.getenv("MAX_MESSAGE_LENGTH", "4000"))

logger = logging.getLogger(__name__)


def create_app(config: dict | None = None) -> Flask:
    """Создаёт и настраивает экземпляр Flask-приложения."""
    app = Flask(__name__)

    default_db_uri = "sqlite:///" + os.path.join(BASE_DIR, "instance", "site.db")
    app.config.update(
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", default_db_uri),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JSON_AS_ASCII=False,
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config:
        app.config.update(config)

    app.json.ensure_ascii = False
    db.init_app(app)

    # Создаём таблицы при старте приложения.
    with app.app_context():
        os.makedirs(os.path.join(BASE_DIR, "instance"), exist_ok=True)
        db.create_all()

    # ------------------------------------------------------------------
    # Маршруты
    # ------------------------------------------------------------------
    @app.route("/", methods=["GET"])
    def index():
        """Главная страница: рендерим чат и историю из базы данных."""
        entries = (
            ChatHistory.query.order_by(ChatHistory.timestamp.asc(), ChatHistory.id.asc())
            .all()
        )
        history_data = [entry.to_dict() for entry in entries]
        return render_template(
            "index.html",
            chat_history=entries,
            history_data=history_data,
            model_name=os.getenv("OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash"),
        )

    @app.route("/chat", methods=["POST"])
    def chat():
        """Обрабатывает сообщение пользователя и возвращает ответ LLM."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Ожидается JSON вида {\"message\": \"...\"}"}), 400

        user_message = data.get("message")
        if not isinstance(user_message, str) or not user_message.strip():
            return jsonify({"error": "Сообщение не может быть пустым"}), 400

        user_message = user_message.strip()
        if len(user_message) > MAX_MESSAGE_LENGTH:
            return jsonify(
                {"error": f"Сообщение слишком длинное (максимум {MAX_MESSAGE_LENGTH} символов)"}
            ), 400

        try:
            # История последних сообщений из БД передаётся модели как контекст.
            llm_reply = chat_with_llm(user_message)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except LLMError as exc:
            logger.error("LLM недоступна: %s", exc)
            return jsonify({"error": f"Не удалось получить ответ от языковой модели: {exc}"}), 502
        except Exception as exc:  # noqa: BLE001
            logger.exception("Непредвиденная ошибка при обращении к LLM")
            return jsonify({"error": f"Внутренняя ошибка при обращении к LLM: {exc}"}), 502

        try:
            entry = ChatHistory(user_message=user_message, llm_reply=llm_reply)
            db.session.add(entry)
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            logger.exception("Ошибка сохранения истории чата")
            return jsonify({"error": f"Не удалось сохранить сообщение в БД: {exc}"}), 500

        return jsonify(
            {
                "reply": llm_reply,
                "id": entry.id,
                "timestamp": entry.to_dict()["timestamp"],
            }
        )

    @app.route("/history", methods=["DELETE"])
    def clear_history():
        """Полностью очищает историю чата."""
        try:
            deleted = ChatHistory.query.delete()
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            logger.exception("Ошибка очистки истории")
            return jsonify({"error": f"Не удалось очистить историю: {exc}"}), 500
        return jsonify({"status": "ok", "deleted": deleted})

    @app.route("/health", methods=["GET"])
    def health():
        """Простой health-check для проверки запущенного сервера."""
        return jsonify({"status": "ok", "model": os.getenv("OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash")})

    # ------------------------------------------------------------------
    # Обработчики ошибок в формате JSON
    # ------------------------------------------------------------------
    @app.errorhandler(404)
    def not_found(_error):
        return jsonify({"error": "Ресурс не найден"}), 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return jsonify({"error": "Метод не поддерживается"}), 405

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify({"error": "Слишком большой запрос"}), 413

    @app.errorhandler(500)
    def server_error(_error):
        return jsonify({"error": "Внутренняя ошибка сервера"}), 500

    return app


app = create_app()


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)
