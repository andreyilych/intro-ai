"""
Модели и сервисный слой лабораторной работы №6.

Содержит:
    * ``db`` — инициализированный экземпляр SQLAlchemy;
    * ``ChatHistory`` — ORM-модель для хранения пар «вопрос — ответ»;
    * ``LLMService`` — обёртку над общим клиентом OpenCode LLM;
    * ``chat_with_llm`` — удобную функцию для вызова LLM из контроллера.

Взаимодействие с языковой моделью идёт через ``common/ai_client.py``:
он вызывает локальный CLI ``opencode run`` с моделью
``opencode-go/deepseek-v4.1-flash`` (подписка OpenCode, без API-ключей).
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy

# ---------------------------------------------------------------------------
# Делаем общий клиент доступным при запуске из папки lab6.
# Путь вычисляется относительно файла, поэтому не зависит от текущей
# рабочей директории: <repo>/lab6/models.py -> <repo>/common.
# ---------------------------------------------------------------------------
_COMMON_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common")
)
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)

from ai_client import chat_with_history as _opencode_chat  # noqa: E402

# Загружаем .env, если он есть (ключи не обязательны — используется подписка).
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:  # pragma: no cover - dotenv входит в requirements.txt
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Настройки по умолчанию. Модель и таймаут можно переопределить в .env.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = os.getenv("OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash")
DEFAULT_TIMEOUT = int(os.getenv("OPENCODE_TIMEOUT", "180"))
DEFAULT_PROMPT_FILE = os.path.join(BASE_DIR, "prompts", "prompt_1.txt")
# Сколько последних пар «вопрос — ответ» из БД передавать модели как контекст.
DEFAULT_HISTORY_LIMIT = int(os.getenv("CHAT_HISTORY_LIMIT", "8"))

# Инициализируем SQLAlchemy для работы с базой данных через Flask.
db = SQLAlchemy()


class LLMError(RuntimeError):
    """Ошибка при обращении к языковой модели."""


class ChatHistory(db.Model):
    """
    Модель SQLAlchemy для хранения истории общения пользователя с LLM.

    Атрибуты:
        id (int): Уникальный идентификатор записи.
        user_message (str): Сообщение пользователя.
        llm_reply (str): Ответ языковой модели.
        timestamp (datetime): Время создания записи (UTC).
    """

    __tablename__ = "chat_history"

    id = db.Column(db.Integer, primary_key=True)
    user_message = db.Column(db.Text, nullable=False)
    llm_reply = db.Column(db.Text, nullable=False)
    timestamp = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
    )

    def to_dict(self) -> dict:
        """Представляет запись в виде словаря для JSON-ответов и шаблонов."""
        ts = self.timestamp
        if ts is not None and ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return {
            "id": self.id,
            "user_message": self.user_message,
            "llm_reply": self.llm_reply,
            "timestamp": ts.isoformat() if ts else None,
        }

    def __repr__(self) -> str:  # pragma: no cover - отладочное представление
        return f"<ChatHistory id={self.id} user={self.user_message[:30]!r}>"


class LLMService:
    """
    Сервис для взаимодействия с языковой моделью через OpenCode.

    Атрибуты:
        sys_prompt (str): Системный промпт, прочитанный из файла.
        model (str): Идентификатор модели в формате ``provider/model``.
        timeout (int): Максимальное время ожидания ответа, секунды.
        max_history_messages (int): Лимит сообщений истории.
    """

    def __init__(
        self,
        prompt_file: str = DEFAULT_PROMPT_FILE,
        model: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        max_history_messages: int = 8,
    ) -> None:
        self.prompt_file = prompt_file
        self.sys_prompt = self._load_prompt(prompt_file)
        self.model = model or os.getenv("OPENCODE_MODEL", DEFAULT_MODEL)
        self.timeout = timeout
        self.max_history_messages = max_history_messages

    @staticmethod
    def _load_prompt(path: str) -> str:
        """Читает системный промпт из текстового файла (UTF-8)."""
        try:
            with open(path, encoding="utf-8") as fh:
                prompt = fh.read().strip()
        except OSError as exc:
            logger.warning("Не удалось прочитать промпт %s: %s. Используется промпт по умолчанию.", path, exc)
            prompt = (
                "Ты — дружелюбный и полезный ассистент. Отвечай на русском языке, "
                "кратко и по существу."
            )
        if not prompt:
            prompt = "Ты — дружелюбный и полезный ассистент. Отвечай на русском языке."
        return prompt

    def chat(
        self,
        message: str,
        history: list[dict] | None = None,
        max_history_messages: int | None = None,
    ) -> str:
        """
        Отправляет сообщение в LLM вместе с системным промптом и историей.

        Аргументы:
            message: Текст сообщения пользователя.
            history: Список сообщений в формате OpenAI
                ``{"role": "user"|"assistant", "content": "..."}``.
            max_history_messages: Сколько последних сообщений истории учесть.

        Возвращает:
            Текст ответа модели.

        Исключения:
            LLMError: если модель недоступна или вернула пустой ответ.
        """
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Сообщение не может быть пустым")

        limit = max_history_messages or self.max_history_messages
        try:
            reply = _opencode_chat(
                message.strip(),
                history=history or [],
                system_prompt=self.sys_prompt,
                model=self.model,
                timeout=self.timeout,
                max_history_messages=limit,
            )
        except Exception as exc:  # noqa: BLE001 - любую ошибку клиента отдаём наверх
            logger.error("Ошибка обращения к LLM: %s", exc)
            raise LLMError(str(exc)) from exc

        reply = (reply or "").strip()
        if not reply:
            raise LLMError("Языковая модель вернула пустой ответ")
        return reply


# Единый экземпляр сервиса для приложения (создаётся лениво).
_llm_service: LLMService | None = None


def get_llm_service() -> LLMService:
    """Возвращает лениво созданный глобальный экземпляр LLMService."""
    global _llm_service
    if _llm_service is None:
        _llm_service = LLMService()
    return _llm_service


def build_history(limit: int = DEFAULT_HISTORY_LIMIT) -> list[dict]:
    """
    Собирает последние сообщения чата из БД в формате для LLM.

    Каждая запись ChatHistory превращается в два сообщения:
    вопрос пользователя и ответ ассистента. Требует контекста приложения Flask.
    """
    rows = (
        ChatHistory.query.order_by(ChatHistory.timestamp.desc(), ChatHistory.id.desc())
        .limit(limit)
        .all()
    )
    messages: list[dict] = []
    for row in reversed(rows):
        messages.append({"role": "user", "content": row.user_message})
        messages.append({"role": "assistant", "content": row.llm_reply})
    return messages


def chat_with_llm(
    user_message: str,
    history: list[dict] | None = None,
) -> str:
    """
    Отправляет сообщение пользователя в LLM и возвращает ответ.

    Аргументы:
        user_message: Сообщение пользователя.
        history: Необязательная история сообщений; если не передана,
            берутся последние записи из БД.

    Возвращает:
        str: Ответ языковой модели.

    Исключения:
        ValueError: пустое сообщение.
        LLMError: ошибка обращения к модели.
    """
    if not isinstance(user_message, str) or not user_message.strip():
        raise ValueError("Сообщение не может быть пустым")

    if history is None:
        try:
            history = build_history()
        except Exception:  # вне контекста приложения работаем без истории
            history = []
    return get_llm_service().chat(user_message, history=history)
