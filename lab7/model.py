"""
Модуль работы с языковой моделью для VK-бота (лабораторная работа №7).

Содержит:
    - LLMService — обёртка над общим клиентом OpenCode из ../common/ai_client.py;
    - chat_with_llm — функция чата с обновлением истории диалога.

Модуль не обращается к VK API, поэтому его можно тестировать отдельно.
Модель задаётся переменной окружения OPENCODE_MODEL
(по умолчанию opencode-go/deepseek-v4.1-flash).
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Dict, List, Optional

# Добавляем папку ../common в sys.path, чтобы импортировать общий AI-клиент.
_COMMON_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)

from ai_client import chat as opencode_chat  # noqa: E402
from ai_client import chat_with_history as opencode_chat_with_history  # noqa: E402

try:
    # Загружаем .env, если он есть рядом с проектом (необязательно для работы).
    import dotenv

    dotenv.load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except Exception:  # pragma: no cover - dotenv может отсутствовать при отдельном тестировании
    pass

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_PROMPT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "prompt_1.txt")
DEFAULT_MAX_HISTORY_MESSAGES = 8
DEFAULT_TIMEOUT = int(os.getenv("OPENCODE_TIMEOUT", "180"))


class LLMService:
    """
    Сервис для взаимодействия с LLM через подписку OpenCode.

    Параметры:
        prompt_file (str): путь к файлу с системным промптом;
        model (str): идентификатор модели provider/model (по умолчанию из OPENCODE_MODEL);
        timeout (int): таймаут ожидания ответа модели в секундах;
        max_history_messages (int): сколько последних сообщений истории передавать модели.
    """

    def __init__(
        self,
        prompt_file: str = DEFAULT_PROMPT_FILE,
        model: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        max_history_messages: int = DEFAULT_MAX_HISTORY_MESSAGES,
    ) -> None:
        with open(prompt_file, encoding="utf-8") as f:
            self.sys_prompt: str = f.read().strip()

        self.model: str = model or os.getenv("OPENCODE_MODEL", DEFAULT_MODEL)
        self.timeout: int = timeout
        self.max_history_messages: int = max_history_messages
        logger.debug("LLMService инициализирован, модель: %s", self.model)

    def chat(self, message: str, history: Optional[List[Dict[str, str]]] = None) -> str:
        """
        Отправляет сообщение в LLM с учётом последних сообщений истории.

        Аргументы:
            message: текст сообщения пользователя;
            history: история диалога в формате [{"role": "user"|"assistant", "content": "..."}].

        Возвращает:
            Текст ответа модели.

        Исключения:
            RuntimeError: если клиент OpenCode не смог получить ответ.
        """
        try:
            response = opencode_chat_with_history(
                message,
                history or [],
                system_prompt=self.sys_prompt,
                model=self.model,
                timeout=self.timeout,
                max_history_messages=self.max_history_messages,
            )
        except Exception as exc:
            logger.error("Ошибка при обращении к LLM: %s", exc)
            raise RuntimeError(f"Не удалось получить ответ от LLM: {exc}") from exc

        if not response or not response.strip():
            raise RuntimeError("LLM вернула пустой ответ")
        return response.strip()


# Экземпляр сервиса по умолчанию (создаётся лениво, чтобы импорт не падал без промпта).
_llm_service: Optional[LLMService] = None


def get_llm_service() -> LLMService:
    """Возвращает общий экземпляр LLMService, создавая его при первом обращении."""
    global _llm_service
    if _llm_service is None:
        _llm_service = LLMService()
    return _llm_service


def trim_history(history: List[Dict[str, str]], max_messages: int = DEFAULT_MAX_HISTORY_MESSAGES) -> None:
    """Обрезает историю, оставляя только последние max_messages сообщений (на месте)."""
    if max_messages <= 0:
        history.clear()
    elif len(history) > max_messages:
        del history[:-max_messages]


def chat_with_llm(
    user_message: str,
    history: Optional[List[Dict[str, str]]] = None,
    max_history_messages: int = DEFAULT_MAX_HISTORY_MESSAGES,
) -> str:
    """
    Чат с LLM: отправляет сообщение, а затем добавляет пару «вопрос-ответ» в history.

    Аргументы:
        user_message: сообщение пользователя;
        history: список истории диалога (изменяется на месте);
        max_history_messages: ограничение длины истории.

    Возвращает:
        Ответ LLM.

    Исключения:
        RuntimeError: при ошибке LLM (история при этом не изменяется).
    """
    if history is None:
        history = []

    llm_response = get_llm_service().chat(user_message, history)

    history.append({"role": "user", "content": user_message})
    history.append({"role": "assistant", "content": llm_response})
    trim_history(history, max_history_messages)
    return llm_response


if __name__ == "__main__":
    # Небольшая ручная проверка: python model.py
    logging.basicConfig(level=logging.INFO)
    demo_history: List[Dict[str, str]] = []
    print(chat_with_llm("Привет! Коротко представься.", demo_history))
    print("История:", demo_history)
