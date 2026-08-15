# Настройка и первый запуск

## 1. Установка

```
cd C:\Users\xxeeg\source\repos\TuringTest
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

## 2. Где брать ключи

Все бесплатные, кредитная карта не требуется.

### Telegram

1. Открыть [@BotFather](https://t.me/BotFather), команда `/newbot`
2. Придумать имя и username (должен заканчиваться на `bot`)
3. Скопировать токен → `TELEGRAM_BOT_TOKEN`

Свой Telegram ID: написать [@userinfobot](https://t.me/userinfobot), он пришлёт число → `ADMIN_USER_IDS`

### Google Gemini (основная модель, лучший русский из бесплатных)

1. aistudio.google.com → войти Google-аккаунтом
2. Get API key → Create API key
3. → `GOOGLE_API_KEY`

Лимит: 1500 запросов/день на Flash.

### OpenRouter (доступ к DeepSeek, Qwen и другим через один ключ)

1. openrouter.ai → зарегистрироваться
2. Keys → Create key
3. → `OPENROUTER_API_KEY`

Лимит бесплатных моделей: 20 запросов/мин, 50/день. После пополнения на $10 — 1000/день.

### Groq (самый быстрый, но русский слабее)

1. console.groq.com → Sign up
2. API Keys → Create API Key
3. → `GROQ_API_KEY`

Лимит: 30 запросов/мин, 1000/день.

### GigaChat (нативный русский, отдельный научный интерес)

1. developers.sber.ru → войти по Сбер ID
2. Создать проект GigaChat API → тариф для физлиц
3. Скопировать **Авторизационные данные** (строка Base64) → `GIGACHAT_AUTH_KEY`

Провайдер сам получает и обновляет access-token.

## 3. Проверка ключей

```
python scripts\check_keys.py
```

Прогоняет один короткий запрос через каждую включённую в `config.yaml` модель и печатает OK или ошибку. Занимает секунд десять.

Проверить конкретные:

```
python scripts\check_keys.py gemini_flash deepseek
```

## 4. Тестовый диалог без Telegram

```
python scripts\dry_run.py
```

Консольный прогон полной сессии E3: ИИ-судья задаёт вопросы, ты отвечаешь с клавиатуры, ИИ-участник отвечает параллельно, в конце судья выносит вердикт с обоснованием. Лог пишется в `export/dry_run.json`.

Параметры:

```
python scripts\dry_run.py --rounds 5 --judge gemini_flash --ai deepseek
python scripts\dry_run.py --heuristic embodied --strategy chaos
python scripts\dry_run.py --auto
```

`--auto` отвечает за человека заглушками — годится, чтобы проверить, что весь конвейер не падает, без ручного ввода.

Это главный инструмент отладки промптов: если судья задаёт вялые вопросы или ИИ-участник палится с первого ответа, правь файлы в `llm/prompts/` и перезапускай.

## 5. Запуск бота

```
python main.py
```

В Telegram: `/start` → согласие → выбор роли.

Проверить, что всё живо: `/admin` (только для ID из `ADMIN_USER_IDS`).

## 6. Рекомендуемая последовательность первого дня

1. `check_keys.py` — убедиться, что API отвечают
2. `dry_run.py --rounds 3 --auto` — конвейер не падает
3. `dry_run.py --rounds 3` — прочитать вопросы судьи, оценить качество промптов
4. Поправить промпты, повторить
5. В `config.yaml` временно `rounds_total: 3`
6. `python main.py`, пройти сессию E3 на себе
7. Вернуть `rounds_total: 10`

## 7. Частые проблемы

| Симптом | Причина |
|---|---|
| `TELEGRAM_BOT_TOKEN is not set` | Не создан `.env` или пустая строка |
| `Нет включённых моделей` | Все `enabled: false` в `config.yaml` |
| `Google 400: API key not valid` | Ключ из другого проекта или с ограничением по IP |
| `OpenRouter 429` | Превышен лимит 50/день — подождать или пополнить |
| `GigaChat oauth 401` | Скопирована не та строка: нужны «Авторизационные данные», не Client ID |
| Бот молчит на `/start` | Запущено два экземпляра одновременно, Telegram рвёт polling |
| `Ячейка не найдена` в `/admin` | Матрица не проинициализирована — удалить `data/config_matrix.json` и перезапустить |

## 8. Сброс данных

```
rmdir /s /q data
```

Матрица, пользователи и сессии пересоздадутся при следующем запуске.
