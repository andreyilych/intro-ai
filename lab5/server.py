"""
Лабораторная работа №5. Серверная часть приложения «Интеллектуальный помощник».

Flask-сервер отдаёт статическую веб-страницу и предоставляет JSON API:
    GET  /             — веб-интерфейс чата (index.html);
    GET  /api/health   — проверка доступности сервера и CLI OpenCode;
    POST /api/chat     — отправка вопроса в LLM и возврат ответа.

В качестве LLM используется модель opencode-go/deepseek-v4.1-flash через
общий клиент ../common/ai_client.py, который вызывает уже авторизованный
CLI `opencode run`. Ключи и токены в проекте не хранятся.

Запуск:
    python server.py
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from flask import Flask, jsonify, request, send_from_directory

# Путь к общему клиенту: lab5/../common/ai_client.py
BASE_DIR = Path(__file__).resolve().parent
COMMON_DIR = BASE_DIR.parent / "common"
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))

from ai_client import DEFAULT_MODEL, chat_with_history  # noqa: E402

# ---------------------------------------------------------------------------
# Настройки сервера и ограничения
# ---------------------------------------------------------------------------
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "5000"))
# Таймаут ожидания ответа LLM (секунды). Должен быть меньше/равен таймауту CLI.
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "120"))
# Сколько последних сообщений истории передавать модели.
MAX_HISTORY_MESSAGES = 8
# Допустимые границы параметров, приходящих с клиента.
TEMPERATURE_MIN, TEMPERATURE_MAX, TEMPERATURE_DEFAULT = 0.0, 1.5, 0.7
MAX_LENGTH_MIN, MAX_LENGTH_MAX, MAX_LENGTH_DEFAULT = 100, 4000, 800
# Предельный размер тела запроса (защита от слишком больших JSON).
MAX_REQUEST_BYTES = 64 * 1024

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("lab5.server")

app = Flask(__name__, static_folder=str(BASE_DIR), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
app.config["JSON_AS_ASCII"] = False


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------
def clamp_float(value: Any, lo: float, hi: float, default: float) -> float:
    """Приводит значение к float и ограничивает диапазоном [lo, hi]."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(lo, min(hi, number))


def clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    """Приводит значение к int и ограничивает диапазоном [lo, hi]."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, number))


def normalize_history(raw_history: Any) -> List[Dict[str, str]]:
    """
    Проверяет и нормализует историю чата, пришедшую с клиента.

    Ожидается список объектов {"role": "user"|"assistant", "content": "..."}.
    Роль "system" от клиента игнорируется — системную инструкцию формирует
    только сервер, чтобы клиент не мог её подменить.
    """
    if not isinstance(raw_history, list):
        return []
    result: List[Dict[str, str]] = []
    for item in raw_history:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).lower()
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        # Ограничиваем длину одного сообщения истории, чтобы не переполнить промпт.
        result.append({"role": role, "content": content[:4000]})
    return result[-MAX_HISTORY_MESSAGES:]


def build_system_prompt(temperature: float, max_length: int) -> str:
    """
    Формирует системную инструкцию для модели.

    ВАЖНО про параметры модели:
    CLI `opencode run` (и общий клиент ai_client.py) не принимает temperature
    и max_tokens напрямую. Поэтому настройки из интерфейса транслируются так:
      1) температура — текстовой инструкцией в системном промпте (стиль ответа:
         низкая температура -> строго и кратко, высокая -> свободнее и креативнее);
      2) максимальная длина — инструкцией «не длиннее N символов» плюс жёсткой
         обрезкой ответа на сервере (см. truncate_reply).
    Это осознанное приближение, а не настоящие sampling-параметры модели.
    """
    if temperature <= 0.3:
        style = (
            "Температура 0.0–0.3: отвечай строго, фактологично, кратко и "
            "предсказуемо, без художественных отступлений."
        )
    elif temperature <= 0.9:
        style = (
            "Температура 0.3–0.9: отвечай по делу, понятным и естественным "
            "языком, допускается умеренная вариативность формулировок."
        )
    else:
        style = (
            "Температура 0.9–1.5: отвечай более свободно и креативно, "
            "допускаются неожиданные идеи и примеры, но ответ должен оставаться "
            "полезным и корректным."
        )
    return (
        "Ты — интеллектуальный помощник в учебном веб-приложении. Отвечай на "
        "русском языке, если пользователь не попросил другой язык. "
        f"{style} "
        f"Ограничение длины: уложись примерно в {max_length} символов; "
        "если вопрос требует большего объёма, дай самое главное и предложи "
        "уточнить детали. Не используй инструменты и не ссылайся на файлы."
    )


def truncate_reply(text: str, max_length: int) -> Tuple[str, bool]:
    """
    Жёстко ограничивает длину ответа max_length символами.

    Возвращает (текст, был_ли_обрезан). Если ответ обрезан, добавляется
    многоточие, а итоговая длина всё равно не превышает max_length.
    """
    text = (text or "").strip()
    if len(text) <= max_length:
        return text, False
    if max_length <= 1:
        return text[:max_length], True
    return text[: max_length - 1].rstrip() + "…", True


# ---------------------------------------------------------------------------
# Маршруты
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Отдаёт главную страницу приложения."""
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/health", methods=["GET"])
def health():
    """Проверка работоспособности сервера и наличия CLI OpenCode."""
    cli_available = bool(shutil.which("opencode")) or os.path.exists(
        os.path.expanduser("~/.opencode/bin/opencode")
    )
    return jsonify(
        {
            "status": "ok" if cli_available else "degraded",
            "model": DEFAULT_MODEL,
            "opencode_cli": cli_available,
            "timeout_seconds": LLM_TIMEOUT,
        }
    ), (200 if cli_available else 503)


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """
    Основной эндпоинт чата.

    Ожидает JSON:
        {
          "message": "текст вопроса",
          "history": [{"role": "user"|"assistant", "content": "..."}],
          "temperature": 0.7,
          "max_length": 800
        }
    Возвращает:
        {"reply": "текст ответа", "truncated": bool, "model": "...",
         "temperature": float, "max_length": int}
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Ожидается JSON-объект в теле запроса."}), 400

    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        return jsonify({"error": "Введите вопрос: поле message не должно быть пустым."}), 400
    message = message.strip()
    if len(message) > 4000:
        return jsonify({"error": "Вопрос слишком длинный (максимум 4000 символов)."}), 400

    history = normalize_history(data.get("history"))
    temperature = clamp_float(
        data.get("temperature", TEMPERATURE_DEFAULT),
        TEMPERATURE_MIN,
        TEMPERATURE_MAX,
        TEMPERATURE_DEFAULT,
    )
    max_length = clamp_int(
        data.get("max_length", MAX_LENGTH_DEFAULT),
        MAX_LENGTH_MIN,
        MAX_LENGTH_MAX,
        MAX_LENGTH_DEFAULT,
    )
    system_prompt = build_system_prompt(temperature, max_length)

    logger.info(
        "Запрос к LLM: %d симв. вопроса, история=%d сообщ., temp=%.2f, max_len=%d",
        len(message),
        len(history),
        temperature,
        max_length,
    )

    try:
        # Вызов общего клиента OpenCode. Он сам запускает `opencode run`
        # в subprocess и возвращает текст ответа модели.
        reply = chat_with_history(
            message,
            history,
            system_prompt=system_prompt,
            timeout=LLM_TIMEOUT,
            max_history_messages=MAX_HISTORY_MESSAGES,
        )
    except TimeoutError:
        logger.warning("Таймаут ожидания ответа LLM (%d с)", LLM_TIMEOUT)
        return (
            jsonify(
                {
                    "error": (
                        f"Модель не ответила за {LLM_TIMEOUT} секунд. "
                        "Попробуйте ещё раз или упростите вопрос."
                    )
                }
            ),
            504,
        )
    except RuntimeError as exc:
        # RuntimeError возникает, если CLI не найден, завершился с ошибкой
        # или превысил таймаут внутри ai_client.chat.
        error_text = str(exc)
        logger.error("Ошибка LLM: %s", error_text)
        if "не ответил за" in error_text or "timed out" in error_text.lower():
            status, user_message = 504, (
                f"Модель не ответила вовремя (таймаут {LLM_TIMEOUT} с). "
                "Попробуйте повторить запрос позже."
            )
        else:
            status, user_message = 502, (
                "Не удалось получить ответ от LLM (CLI OpenCode недоступен "
                "или вернул ошибку). Проверьте, что OpenCode установлен и "
                "выполнен вход, затем повторите запрос."
            )
        return jsonify({"error": user_message, "details": error_text}), status
    except Exception:  # noqa: BLE001 — страховка от неожиданных сбоев
        logger.exception("Непредвиденная ошибка при обращении к LLM")
        return (
            jsonify(
                {
                    "error": (
                        "Внутренняя ошибка сервера при обращении к модели. "
                        "Подробности записаны в лог сервера."
                    )
                }
            ),
            500,
        )

    if not reply or not reply.strip():
        logger.error("Модель вернула пустой ответ")
        return (
            jsonify({"error": "Модель вернула пустой ответ. Попробуйте переформулировать вопрос."}),
            502,
        )

    reply, truncated = truncate_reply(reply, max_length)
    logger.info("Ответ получен: %d симв., обрезан=%s", len(reply), truncated)
    return jsonify(
        {
            "reply": reply,
            "truncated": truncated,
            "model": DEFAULT_MODEL,
            "temperature": temperature,
            "max_length": max_length,
        }
    )


# ---------------------------------------------------------------------------
# Обработчики HTTP-ошибок в формате JSON
# ---------------------------------------------------------------------------
@app.errorhandler(400)
def bad_request(error):
    return jsonify({"error": "Некорректный запрос."}), 400


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "API-эндпоинт не найден."}), 404
    return "Страница не найдена", 404


@app.errorhandler(405)
def method_not_allowed(error):
    return jsonify({"error": "Метод не поддерживается для этого адреса."}), 405


@app.errorhandler(413)
def payload_too_large(error):
    return jsonify({"error": "Слишком большой запрос."}), 413


@app.errorhandler(500)
def internal_error(error):
    return jsonify({"error": "Внутренняя ошибка сервера."}), 500


if __name__ == "__main__":
    # host=127.0.0.1 — сервер доступен только локально, без выхода в сеть.
    logger.info("Запуск сервера на http://%s:%d (модель: %s)", HOST, PORT, DEFAULT_MODEL)
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
