"""
Общий клиент для обращения к LLM через подписку OpenCode.

Клиент не требует API-ключей: он вызывает установленный локально CLI
`opencode run`, который использует текущую авторизацию пользователя
(подписку OpenCode) и модель `opencode-go/deepseek-v4.1-flash`.

Пример:
    from common.ai_client import chat
    answer = chat([{"role": "user", "content": "Привет!"}])
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Dict, Iterable, List, Optional

DEFAULT_MODEL = os.getenv("OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash")
DEFAULT_TIMEOUT = int(os.getenv("OPENCODE_TIMEOUT", "180"))

# Инструкция, которая удерживает агента OpenCode в режиме обычного чата.
CHAT_ONLY_NOTE = (
    "Ты — текстовый ассистент. Не вызывай инструменты, не читай и не изменяй файлы. "
    "Просто верни ответ на русском языке в виде обычного текста."
)


def format_messages(messages: Iterable[Dict[str, str]]) -> str:
    """Преобразует список сообщений чата в один текстовый промпт для CLI."""
    blocks: List[str] = []
    for msg in messages:
        role = (msg.get("role") or "user").lower()
        content = msg.get("content") or ""
        if role == "system":
            blocks.append(f"[Системная инструкция]\n{content}")
        elif role == "assistant":
            blocks.append(f"[Предыдущий ответ ассистента]\n{content}")
        else:
            blocks.append(f"[Сообщение пользователя]\n{content}")
    blocks.append("[Ответ ассистента]")
    return "\n\n".join(blocks)


def chat(
    messages: Iterable[Dict[str, str]],
    *,
    model: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    cwd: Optional[str] = None,
) -> str:
    """
    Отправляет историю сообщений в OpenCode и возвращает текст ответа модели.

    Аргументы:
        messages: список словарей вида {"role": "system"|"user"|"assistant", "content": "..."}.
        model: идентификатор модели в формате provider/model.
        timeout: максимальное время ожидания ответа в секундах.
        cwd: рабочая директория для запуска CLI (по умолчанию текущая).

    Возвращает:
        Текст ответа модели.

    Исключения:
        RuntimeError: если CLI OpenCode не найден или завершился с ошибкой.
    """
    messages = list(messages)
    if any((m.get("role") or "").lower() == "system" for m in messages):
        messages = [
            {
                "role": "system",
                "content": (m.get("content") or "") + "\n\n" + CHAT_ONLY_NOTE,
            }
            if (m.get("role") or "").lower() == "system"
            else m
            for m in messages
        ]
    else:
        messages = [{"role": "system", "content": CHAT_ONLY_NOTE}] + messages

    prompt = format_messages(messages)
    model = model or DEFAULT_MODEL

    opencode_bin = shutil.which("opencode")
    if not opencode_bin:
        # Типичное место установки OpenCode, если PATH не содержит его.
        candidate = os.path.expanduser("~/.opencode/bin/opencode")
        if os.path.exists(candidate):
            opencode_bin = candidate
        else:
            raise RuntimeError(
                "CLI opencode не найден. Установите OpenCode или добавьте его в PATH."
            )

    cmd = [
        opencode_bin,
        "run",
        "--model",
        model,
        "--format",
        "json",
        "--archived",
    ]
    try:
        proc = subprocess.run(
            cmd,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout,
            cwd=cwd,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"OpenCode не ответил за {timeout} секунд") from exc

    answer_parts: List[str] = []
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "text":
            text = (event.get("part") or {}).get("text")
            if text:
                answer_parts.append(text)

    if answer_parts:
        return "".join(answer_parts).strip()

    # Резервный разбор: если формат JSON не сработал, используем обычный вывод.
    fallback = (proc.stdout or "").strip()
    if fallback:
        return fallback

    error_text = (proc.stderr or "").strip()
    raise RuntimeError(
        f"OpenCode завершился с кодом {proc.returncode}: {error_text or 'пустой ответ'}"
    )


def chat_with_history(
    user_message: str,
    history: Optional[List[Dict[str, str]]] = None,
    *,
    system_prompt: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    max_history_messages: int = 8,
) -> str:
    """
    Удобная обёртка: system prompt + последние сообщения истории + новый вопрос.

    В history сообщения хранятся в формате OpenAI: {"role": ..., "content": ...}.
    """
    messages: List[Dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    if history:
        messages.extend(history[-max_history_messages:])
    messages.append({"role": "user", "content": user_message})
    return chat(messages, model=model, timeout=timeout)


if __name__ == "__main__":
    print(chat([{"role": "user", "content": "Ответь одним словом: OK"}]))
