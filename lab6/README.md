# Лабораторная работа №6 — Flask + SQLAlchemy + LLM

Веб-приложение «AI Чат» на Flask: пользователь общается с языковой моделью,
история диалога сохраняется в базе данных SQLite через SQLAlchemy, а в качестве
LLM используется **OpenCode** (модель `opencode-go/deepseek-v4.1-flash`).

Вместо YandexGPT / Ollama применяется общий клиент
[`../common/ai_client.py`](../common/ai_client.py), который вызывает локальный
CLI `opencode run` с текущей подпиской OpenCode — API-ключи не требуются.

## Возможности

- Чат в браузере на русском языке: отправка сообщений без перезагрузки (`fetch`).
- История диалога хранится в SQLite (`instance/site.db`) и отображается при загрузке.
- Ассистент помнит контекст: последние `CHAT_HISTORY_LIMIT` пар «вопрос — ответ»
  из БД передаются модели вместе с системным промптом `prompts/prompt_1.txt`.
- Индикатор набора текста, безопасный рендеринг ответов (без XSS), подсветка
  блоков кода и жирного текста, автоувеличение поля ввода.
- Обработка ошибок: пустое/слишком длинное сообщение — HTTP 400, недоступность
  LLM — HTTP 502, ошибки БД — HTTP 500 (везде JSON с полем `error`).
- Очистка истории кнопкой «Очистить» с подтверждением в модальном окне
  (`DELETE /history`).
- Адаптивная вёрстка для десктопа и мобильных устройств, SVG-логотип.

## Структура проекта

```
lab6/
├── app.py                  # Контроллер: Flask-приложение и маршруты
├── models.py               # Модель ChatHistory, LLMService, chat_with_llm
├── prompts/
│   └── prompt_1.txt        # Системный промпт ассистента «Искра»
├── templates/
│   └── index.html          # Шаблон чата (Jinja2)
├── static/
│   ├── style.css           # Стили интерфейса
│   └── script.js           # Клиентская логика (fetch, история, очистка)
├── tests/
│   └── test_app.py         # Интеграционные тесты через Flask test_client
├── lab6_flask_llm.ipynb    # Исполненный ноутбук с демонстрацией и тестами
├── requirements.txt        # Зависимости
├── .env.example            # Пример переменных окружения (без секретов)
└── README.md
```

Архитектура построена по схеме **MVC**:

| Слой | Где находится | Назначение |
|------|---------------|------------|
| Model | `models.py` | ORM-модель `ChatHistory`, работа с БД и сервисом LLM |
| View | `templates/index.html`, `static/` | Отображение чата и взаимодействие с пользователем |
| Controller | `app.py` | Приём HTTP-запросов, валидация, вызов LLM, сохранение в БД |

## Установка и запуск

Требования: Python 3.10+, установленный и авторизованный OpenCode CLI
(`opencode` в `PATH` или `~/.opencode/bin/opencode`), доступ в сеть.

```bash
# 1. Зависимости (внутри репозитория можно использовать общий requirements.txt)
pip install --break-system-packages -r requirements.txt
# или только для lab6:
pip install --break-system-packages flask flask-sqlalchemy python-dotenv

# 2. (Необязательно) локальная конфигурация — без секретов
cp .env.example .env

# 3. Запуск из папки lab6
cd lab6
python app.py
```

Приложение будет доступно по адресу <http://127.0.0.1:5000>.
При старте автоматически создаются папка `instance/` и таблица `chat_history`
в `instance/site.db`.

Проверка, что CLI OpenCode работает:

```bash
opencode run --model opencode-go/deepseek-v4.1-flash "Ответь одним словом: OK"
```

## Как работает интеграция с OpenCode

1. `app.py` при `POST /chat` валидирует сообщение и вызывает `chat_with_llm()`.
2. `models.py` (`chat_with_llm` → `LLMService.chat`) собирает:
   - системный промпт из `prompts/prompt_1.txt`;
   - последние `CHAT_HISTORY_LIMIT` (по умолчанию 8) пар «вопрос — ответ» из БД;
   - новое сообщение пользователя.
3. Данные передаются в `common/ai_client.chat_with_history()`, который
   формирует текстовый промпт и запускает `opencode run --model ... --format json`.
4. Ответ модели возвращается в `app.py`, сохраняется в `ChatHistory`
   (`user_message`, `llm_reply`, `timestamp`) и отправляется клиенту в JSON.
5. Клиент (`static/script.js`) добавляет ответ в ленту без перезагрузки страницы.

Путь к `common/` вычисляется относительно `models.py`, поэтому импорт
`ai_client` работает при запуске из папки `lab6` и из любой другой директории.
`common/ai_client.py` не изменялся.

## HTTP API

| Метод | Маршрут | Описание |
|-------|---------|----------|
| `GET` | `/` | Страница чата с историей из БД |
| `POST` | `/chat` | `{"message": "..."}` → `{"reply", "id", "timestamp"}`; ошибки: 400/502/500 |
| `DELETE` | `/history` | Очистка истории → `{"status": "ok", "deleted": N}` |
| `GET` | `/health` | `{"status": "ok", "model": "..."}` |

Примеры:

```bash
curl http://127.0.0.1:5000/health

curl -X POST http://127.0.0.1:5000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Привет! Назови столицу Франции одним словом."}'

# Пустое сообщение — 400
curl -i -X POST http://127.0.0.1:5000/chat \
  -H "Content-Type: application/json" -d '{"message": "   "}'

# Очистка истории
curl -X DELETE http://127.0.0.1:5000/history
```

## Переменные окружения

| Переменная | Значение по умолчанию | Назначение |
|------------|-----------------------|------------|
| `OPENCODE_MODEL` | `opencode-go/deepseek-v4.1-flash` | Модель OpenCode |
| `OPENCODE_TIMEOUT` | `180` | Таймаут ответа LLM, сек |
| `CHAT_HISTORY_LIMIT` | `8` | Сколько последних пар из БД передавать как контекст |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Адрес и порт сервера |
| `FLASK_DEBUG` | `0` | Режим отладки Flask (`1` — включить) |
| `DATABASE_URL` | `sqlite:///<lab6>/instance/site.db` | Строка подключения SQLAlchemy |

Секреты и `.env` в репозиторий не добавляются (`.env` в `.gitignore`).

## Тестирование

### Автоматические тесты (реальный запрос к LLM)

```bash
cd lab6
python tests/test_app.py
```

Тесты используют временную БД и `app.test_client()`:

- `GET /` возвращает 200 и HTML-страницу чата;
- пустое сообщение и не-JSON возвращают 400 с JSON-ошибкой;
- `POST /chat` с реальным сообщением возвращает ответ LLM, запись сохраняется
  в БД и появляется на главной странице;
- `DELETE /history` очищает историю.

### Ноутбук

`lab6_flask_llm.ipynb` содержит описание архитектуры MVC, демонстрацию работы
`LLMService` и тестового клиента Flask через `test_client` (реальный запрос
к LLM) с сохранёнными выводами. Перезапуск:

```bash
jupyter nbconvert --to notebook --execute --inplace lab6_flask_llm.ipynb
```
