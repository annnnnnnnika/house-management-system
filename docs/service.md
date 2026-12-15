# Запуск и проверка сервера

## Docker Compose

Команда `docker compose up --build` собирает образ API и поднимает PostgreSQL с постоянным томом. Compose ждёт PostgreSQL, запускает миграции Alembic и заполняет локальную базу. API стартует после успешной работы мигратора. HTTP слушает только loopback хоста. Локальные реквизиты Compose предназначены для разработки.

| Маршрут | Назначение | Условие готовности |
|---|---|---|
| GET /health | Проверка живости | Процесс отвечает 200 и {"status":"ok"}. БД не запрашивается. |
| GET /ready | Проверка готовности | PostgreSQL доступен и применена ожидаемая версия схемы. |
| GET /version | Идентификация сборки | Ответ содержит version и environment. |

При отказе базы /ready отвечает 503 в формате problem+json. /health остаётся доступен. Журнал API выводится в stdout по одному JSON-объекту на строку. Идентификатор из заголовка X-Request-Id переносится в ответ, если проходит проверку формата. В журнале сохраняется шаблон маршрута без параметров запроса.

## Настройки

Для запуска Python напрямую создайте `.env` в корне на основе `.env.example`. `DATABASE_URL` обязателен. Порт приложения принимает целые числа от 1 до 65535. Неизвестный ключ из `.env` отклоняется. Переменные окружения переопределяют файл. Неизвестная переменная процесса игнорируется. Демоданные можно загружать только с APP_ENV=development и DEMO_ENABLED=true. SIGNING_SECRET обязателен и должен содержать минимум 32 символа. Для внешней среды нужен отдельный секрет и HTTPS. Если адрес клиента или порт отличаются от http://localhost:8000, задайте публичный origin приложения через PUBLIC_ORIGIN, для Compose через HMS_PUBLIC_ORIGIN.

```bash
uv sync --directory backend --locked
uv run --project backend --locked python -m hms
```

Пример DATABASE_URL предполагает доступ к PostgreSQL с хоста. Для штатного локального запуска используйте Compose. Сервис готовности сообщит об ошибке, если адрес базы недоступен.

## Проверки

```bash
cd backend
uv sync --locked
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy src tests
uv run --locked pytest --cov=hms --cov-branch --cov-fail-under=70
```

GitHub Actions также собирает образ и проверяет живость, соединение с базой и непривилегированного пользователя в Compose.
