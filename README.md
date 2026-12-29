# intro-ai — лабораторные работы

Выполненные лабораторные работы по курсу «Введение в искусственный интеллект» (intro-ai).
Репозиторий: <https://github.com/andreyilych/intro-ai>

Все задания с официальных страниц курса:
<https://fedyaevys.ru/intro-ai/>

## Используемая модель ИИ

В лабораторных №4–№7 вместо ChatGPT / YandexGPT / Ollama используется
**подписка OpenCode** и модель **`opencode-go/deepseek-v4.1-flash`**.

Обращение к модели идёт через локальный CLI `opencode run` (без API-ключей
и без хранения секретов в коде). Общий клиент находится в
[`common/ai_client.py`](common/ai_client.py).

> Требуется установленный и авторизованный OpenCode CLI (`opencode`),
> а также сеть для обращения к провайдеру `opencode-go`.

## Структура проекта

```
intro-ai/
├── common/                 # общий клиент для обращения к OpenCode LLM
│   └── ai_client.py
├── data/
│   └── diabetes.csv        # датасет Pima Indians Diabetes (лабы 1–3)
├── lab1/                   # Задача регрессии (ipynb)
├── lab2/                   # Задача классификации, SVM (ipynb)
├── lab3/                   # Понижение размерности (ipynb)
├── lab4/                   # Инструменты для создания prompts (json/md/ipynb)
├── lab5/                   # Веб-приложение HTML+JS + LLM (Flask-прокси)
├── lab6/                   # Flask + SQLAlchemy + LLM (MVC-чат)
├── lab7/                   # VK-бот вместо Telegram-бота
├── requirements.txt        # зависимости для всех лабораторных
└── README.md
```

## Безопасность

В репозиторий **не попадают** секреты и токены:

- реальные `.env` (с `VK_GROUP_TOKEN` и др.) игнорируются `.gitignore`;
- в репозитории лежат только `.env.example` с пустыми/фиктивными значениями;
- авторизация OpenCode хранится вне проекта (в профиле пользователя),
  в коде нет API-ключей — используется локальный CLI `opencode run`;
- логи, SQLite-базы и `__pycache__` также игнорируются.

## Лабораторные работы

| № | Тема | Что сдаётся | Где смотреть |
|---|------|-------------|--------------|
| 1 | Задача регрессии | Исполненный ноутбук `lab1_regression.ipynb` + теория | [`lab1/`](lab1/) |
| 2 | Задача классификации (SVM) | Исполненный ноутбук `lab2_classification.ipynb` + теория | [`lab2/`](lab2/) |
| 3 | Понижение размерности (PCA, LDA, SVD, KernelPCA) | Исполненный ноутбук `lab3_dimensionality.ipynb` + теория | [`lab3/`](lab3/) |
| 4 | Инструменты для создания prompts | `prompts.json`, `results.json`, `marketing_description.md`, `lab4_prompts.ipynb` | [`lab4/`](lab4/) |
| 5 | Основы интеграции LLM | Веб-приложение (`index.html`, `script.js`, `style.css`, `server.py`) + демо-ноутбук | [`lab5/`](lab5/) |
| 6 | Интеграция с веб-приложениями | Flask-приложение (`app.py`, `models.py`, шаблоны, статика) + демо-ноутбук | [`lab6/`](lab6/) |
| 7 | Интеграция с мобильными приложениями | **VK-бот** (`bot.py`, `model.py`, тесты) + демо-ноутбук | [`lab7/`](lab7/) |

## Быстрый старт

```bash
# 1. Зависимости
pip install -r requirements.txt

# 2. Проверка доступа к модели через OpenCode
python common/ai_client.py

# 3. Запуск веб-приложений
cd lab5 && python server.py          # http://127.0.0.1:5000
cd lab6 && python app.py             # http://127.0.0.1:5000

# 4. VK-бот (после настройки .env)
cd lab7 && cp .env.example .env       # вписать VK_GROUP_TOKEN и VK_GROUP_ID
python bot.py
```

Подробные инструкции по каждой лабораторной находятся в `README.md`
соответствующих папок.
