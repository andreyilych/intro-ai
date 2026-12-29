"""
VK-бот с интеграцией LLM (лабораторная работа №7).

Бот принимает сообщения сообщества ВКонтакте через Long Poll API,
обрабатывает команды /start, /help, /clear и обычные текстовые сообщения,
передавая их языковой модели (см. model.py).

Запуск:
    python bot.py

Необходимые переменные окружения (файл .env или окружение):
    VK_GROUP_TOKEN — токен сообщества VK с правами на сообщения;
    VK_GROUP_ID    — числовой ID сообщества (необязательно, но рекомендуется);
    OPENCODE_MODEL — модель OpenCode (по умолчанию opencode-go/deepseek-v4.1-flash).
"""

from __future__ import annotations

import logging
import os
import random
import sys
import time
from logging.handlers import RotatingFileHandler
from typing import Callable, Dict, List, Optional

from model import chat_with_llm as default_chat_with_llm
from model import DEFAULT_MAX_HISTORY_MESSAGES

# ---------------------------------------------------------------------------
# Логирование: файл logs/bot.log (с ротацией) + консоль
# ---------------------------------------------------------------------------
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "bot.log")


def setup_logging() -> logging.Logger:
    """Настраивает корневой логгер: RotatingFileHandler + StreamHandler."""
    formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    root = logging.getLogger()
    if root.handlers:
        root.handlers.clear()
    root.setLevel(logging.DEBUG)

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(logging.INFO)

    root.addHandler(file_handler)
    root.addHandler(stream_handler)

    # Приглушаем избыточные логи сторонних библиотек.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("vk_api").setLevel(logging.WARNING)
    return logging.getLogger(__name__)


logger = setup_logging()

# Тексты ответов бота
WELCOME_TEXT = (
    "Привет! Я AI-ассистент сообщества. Задайте любой вопрос — я постараюсь помочь.\n"
    "Команды: /help — справка, /clear — очистить историю диалога."
)
HELP_TEXT = (
    "Доступные команды:\n"
    "/start — приветствие и начало работы;\n"
    "/help — эта справка;\n"
    "/clear — очистить историю нашего диалога.\n"
    "Просто напишите сообщение, чтобы задать вопрос AI-ассистенту."
)
CLEAR_TEXT = "История диалога очищена. Можете начать новый разговор."
EMPTY_MESSAGE_TEXT = "Кажется, вы отправили пустое сообщение. Напишите вопрос текстом."
LLM_ERROR_TEXT = (
    "Извините, не удалось получить ответ от AI-ассистента. "
    "Попробуйте повторить вопрос чуть позже."
)
SEND_ERROR_TEXT = "Не удалось отправить сообщение, попробуйте позже."

MAX_VK_MESSAGE_LENGTH = 4000


class ConfigError(RuntimeError):
    """Ошибка конфигурации бота (отсутствует токен и т.п.)."""


def load_config(env_file: Optional[str] = None) -> Dict[str, Optional[str]]:
    """
    Загружает настройки из .env (если есть) и переменных окружения.

    Возвращает словарь с ключами VK_GROUP_TOKEN, VK_GROUP_ID, OPENCODE_MODEL.
    Бросает ConfigError с понятным сообщением, если токен не задан.
    """
    try:
        import dotenv

        env_path = env_file or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
        if os.path.exists(env_path):
            dotenv.load_dotenv(env_path)
        else:
            logger.debug("Файл .env не найден (%s), используются переменные окружения", env_path)
    except ImportError:
        logger.warning("python-dotenv не установлен, используются только переменные окружения")

    token = (os.getenv("VK_GROUP_TOKEN") or "").strip()
    if not token:
        raise ConfigError(
            "Не задан VK_GROUP_TOKEN. Скопируйте .env.example в .env и укажите токен "
            "сообщества ВКонтакте (права: сообщения), либо задайте переменную окружения "
            "VK_GROUP_TOKEN."
        )

    group_id = (os.getenv("VK_GROUP_ID") or "").strip() or None
    model = (os.getenv("OPENCODE_MODEL") or "").strip() or None
    return {
        "VK_GROUP_TOKEN": token,
        "VK_GROUP_ID": group_id,
        "OPENCODE_MODEL": model,
    }


def split_message(text: str, max_length: int = MAX_VK_MESSAGE_LENGTH) -> List[str]:
    """Разбивает длинный текст на части, чтобы не превысить лимит длины сообщения VK."""
    if len(text) <= max_length:
        return [text]
    parts: List[str] = []
    while text:
        parts.append(text[:max_length])
        text = text[max_length:]
    return parts


def extract_message(event_object) -> Optional[dict]:
    """
    Извлекает словарь сообщения из объекта события message_new.

    В разных версиях VK Long Poll объект события может быть либо самим
    сообщением, либо обёрткой {"message": {...}, "client_info": {...}}.
    """
    if isinstance(event_object, dict):
        if isinstance(event_object.get("message"), dict):
            return event_object["message"]
        if "peer_id" in event_object:
            return event_object
    return None


class VKBot:
    """
    Логика VK-бота, отделённая от транспорта VK API.

    Аргументы:
        api: объект с методом messages.send(...) (реальный vk_api или mock в тестах);
        group_id: ID сообщества (для фильтрации исходящих сообщений);
        llm_chat: функция чата с LLM (по умолчанию model.chat_with_llm);
        max_history_messages: ограничение длины истории на пользователя.
    """

    def __init__(
        self,
        api,
        group_id: Optional[str] = None,
        llm_chat: Optional[Callable[..., str]] = None,
        max_history_messages: int = DEFAULT_MAX_HISTORY_MESSAGES,
    ) -> None:
        self.api = api
        self.group_id = str(group_id) if group_id else None
        self.llm_chat = llm_chat
        self.max_history_messages = max_history_messages
        # История диалогов: ключ — peer_id (для личных сообщений совпадает с user_id).
        self.histories: Dict[int, List[Dict[str, str]]] = {}

    # --- работа с историей -------------------------------------------------
    def get_history(self, peer_id: int) -> List[Dict[str, str]]:
        """Возвращает список истории диалога пользователя (создаёт пустой при необходимости)."""
        return self.histories.setdefault(peer_id, [])

    def clear_history(self, peer_id: int) -> None:
        """Очищает историю диалога пользователя."""
        self.histories[peer_id] = []

    # --- отправка сообщений ------------------------------------------------
    def send_message(self, peer_id: int, text: str) -> None:
        """Отправляет текстовое сообщение в VK (с разбиением длинного текста)."""
        for part in split_message(text):
            try:
                self.api.messages.send(
                    peer_id=peer_id,
                    message=part,
                    random_id=random.randint(1, 2**31 - 1),
                )
            except Exception as exc:
                logger.error("Ошибка отправки сообщения в peer_id=%s: %s", peer_id, exc)

    # --- обработка команд и сообщений -------------------------------------
    def handle_command(self, peer_id: int, text: str) -> Optional[str]:
        """
        Обрабатывает команды /start, /help, /clear.

        Возвращает текст ответа, если команда распознана, иначе None.
        """
        # Отбрасываем возможный суффикс вида /help@community_name
        command = text.strip().split()[0].split("@")[0].lower()
        if command == "/start":
            return WELCOME_TEXT
        if command == "/help":
            return HELP_TEXT
        if command == "/clear":
            self.clear_history(peer_id)
            return CLEAR_TEXT
        return None

    def handle_text(
        self,
        peer_id: int,
        user_id: int,
        text: str,
        from_bot: bool = False,
        is_outgoing: bool = False,
    ) -> Optional[str]:
        """
        Обрабатывает входящее текстовое сообщение и возвращает ответ бота.

        Возвращает None, если сообщение нужно проигнорировать (своё/пустое)
        или если ответ не требуется. Транспорт (отправку) выполняет вызывающий код,
        что упрощает тестирование.
        """
        # Игнорируем исходящие и собственные сообщения сообщества.
        if is_outgoing or from_bot:
            logger.debug("Пропущено исходящее/своё сообщение peer_id=%s", peer_id)
            return None
        if self.group_id and user_id is not None and int(user_id) == -int(self.group_id):
            logger.debug("Пропущено сообщение от самого сообщества peer_id=%s", peer_id)
            return None

        if not text or not text.strip():
            logger.debug("Пропущено пустое сообщение peer_id=%s", peer_id)
            return None

        text = text.strip()

        # Команды обрабатываются без обращения к LLM.
        if text.startswith("/"):
            command_response = self.handle_command(peer_id, text)
            if command_response is not None:
                logger.info("Команда %s от peer_id=%s", text.split()[0], peer_id)
                return command_response
            # Неизвестная команда — передаём как обычный текст в LLM.

        history = self.get_history(peer_id)
        logger.debug("История peer_id=%s: %s", peer_id, history)

        try:
            if self.llm_chat is not None:
                response = self.llm_chat(text, history, max_history_messages=self.max_history_messages)
            else:
                response = default_chat_with_llm(text, history, max_history_messages=self.max_history_messages)
        except Exception as exc:
            logger.exception("Ошибка LLM при обработке сообщения peer_id=%s: %s", peer_id, exc)
            return LLM_ERROR_TEXT

        if not response:
            logger.error("LLM вернула пустой ответ peer_id=%s", peer_id)
            return LLM_ERROR_TEXT

        return response

    def process_message(self, message: dict) -> Optional[str]:
        """
        Полностью обрабатывает объект сообщения VK: определяет отправителя,
        вызывает обработчик и отправляет ответ. Возвращает отправленный ответ
        или None, если сообщение проигнорировано/не отправлено.
        """
        if not isinstance(message, dict):
            return None

        peer_id = message.get("peer_id")
        from_id = message.get("from_id")
        if peer_id is None:
            logger.warning("Сообщение без peer_id: %s", message)
            return None

        text = message.get("text") or ""
        is_outgoing = bool(message.get("out"))
        from_bot = from_id is not None and int(from_id) < 0

        try:
            response = self.handle_text(
                peer_id=int(peer_id),
                user_id=int(from_id) if from_id is not None else None,
                text=text,
                from_bot=from_bot,
                is_outgoing=is_outgoing,
            )
        except Exception as exc:
            # Любая непредвиденная ошибка не должна ронять LongPoll-цикл.
            logger.exception("Ошибка обработки сообщения peer_id=%s: %s", peer_id, exc)
            response = LLM_ERROR_TEXT

        if response is None:
            return None

        self.send_message(int(peer_id), response)
        logger.info("Ответ отправлен peer_id=%s (%d символов)", peer_id, len(response))
        return response

    def process_event(self, event) -> Optional[str]:
        """Обрабатывает событие Long Poll; реагирует только на message_new."""
        event_type = getattr(event, "type", None)
        if event_type is None and isinstance(event, dict):
            event_type = event.get("type")
        # VkBotLongPoll возвращает enum VkBotEventType — сравниваем по значению.
        event_type_value = getattr(event_type, "value", event_type)
        if event_type_value != "message_new":
            logger.debug("Пропущено событие типа %s", event_type_value)
            return None

        event_object = getattr(event, "object", None)
        if event_object is None and isinstance(event, dict):
            event_object = event.get("object")
        message = extract_message(event_object)
        if message is None:
            logger.warning("Не удалось извлечь сообщение из события: %s", event_object)
            return None
        return self.process_message(message)


def create_vk_api(token: str):
    """Создаёт объект API ВКонтакте (vk_api.VkApi(...).get_api()) по токену сообщества."""
    import vk_api

    vk_session = vk_api.VkApi(token=token)
    return vk_session, vk_session.get_api()


def run_longpoll(bot: VKBot, vk_session, group_id: Optional[str] = None) -> None:
    """
    Запускает бесконечный цикл приёма событий Bots Long Poll (сообщество VK).

    Для токена сообщества используется именно VkBotLongPoll: он вызывает
    groups.getLongPollServer, тогда как VkLongPoll (messages.getLongPollServer)
    предназначен для пользовательского токена и с токеном сообщества
    возвращает ошибку авторизации.

    Ошибки сети/обработки логируются, цикл продолжает работу.
    """
    from vk_api.bot_longpoll import VkBotLongPoll

    if not group_id:
        raise ConfigError(
            "Для Bots Long Poll необходим VK_GROUP_ID — укажите ID сообщества в .env."
        )

    longpoll = VkBotLongPoll(vk_session, group_id=int(group_id))
    logger.info("VK-бот запущен и ожидает сообщения (Bots Long Poll)...")

    for event in longpoll.listen():
        try:
            bot.process_event(event)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            logger.exception("Ошибка в цикле Long Poll: %s", exc)


def main() -> None:
    """Точка входа: загрузка конфигурации, создание API и запуск Long Poll."""
    try:
        config = load_config()
    except ConfigError as exc:
        logger.error("%s", exc)
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        raise SystemExit(1)

    token = config["VK_GROUP_TOKEN"]
    group_id = config["VK_GROUP_ID"]

    try:
        vk_session, vk = create_vk_api(token)
    except Exception as exc:
        logger.error("Не удалось подключиться к VK API: %s", exc)
        print(f"Ошибка подключения к VK API: {exc}", file=sys.stderr)
        raise SystemExit(1)

    bot = VKBot(api=vk, group_id=group_id)
    try:
        run_longpoll(bot, vk_session, group_id=group_id)
    except KeyboardInterrupt:
        logger.info("VK-бот остановлен пользователем (Ctrl-C)")
    except Exception as exc:
        logger.exception("Критическая ошибка работы бота: %s", exc)
        print(f"Критическая ошибка: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
