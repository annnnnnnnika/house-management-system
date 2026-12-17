# Контейнеры HMS

```mermaid
flowchart TD
  Browser["Браузер · жилец, сотрудники и оператор"] -->|"Локальный интерфейс и API · HTTP"| Web["Web · Nginx stable и React 19"]
  subgraph HMS["HMS"]
    Web -->|"Проксирование /v1 · HTTP"| API["API · Python 3.13 и FastAPI"]
    API -->|"Чтение и транзакции · SQL/TCP"| DB[("PostgreSQL 17 · данные и outbox")]
    API -->|"Сводка по ревизии · RESP/TCP"| Cache[("Valkey 8 · кеш сводок")]
    Worker["Worker · Python 3.13"] -->|"Inbox и проверка прав · SQL/TCP"| DB
    Relay["Relay"] -->|"Outbox · SQL/TCP"| DB
    Expiry["Expiry"] -->|"Истечение попыток · SQL/TCP"| DB
    Relay -->|"ReportPublished и PaymentSucceeded/Failed · AMQP"| Broker["RabbitMQ 4 · очереди"]
    Broker -->|"Доставка подписчикам · AMQP"| Worker
    Worker -->|"Сброс старой ревизии · RESP/TCP"| Cache
  end
  Worker -->|"Демо-уведомление · SMTP"| Mail["Mailpit · приём писем"]
```

| Контейнер | Основание | Появляется при |
|---|---|---|
| Web | NFR-06 и единый origin из ADR 0004 | Запуске с compose.web.yaml |
| API | ADR 0002–0004 | Запуске сервера |
| PostgreSQL | ADR 0002–0003 | Добавлении хранения |
| Expiry | Истечение попыток | Запуске сервера |
| Relay, worker и RabbitMQ | ADR 0003, NFR-04 | Включении доставки событий |
| Valkey | ADR 0005, NFR-01 | Включении кеша сводок |

Локальный Nginx отдаёт сборку React и проксирует API, Swagger и технические точки. Для внешнего доступа требуется TLS. Версии зависимостей приведены в lock-файлах, образы — в Compose и Dockerfile. API, мигратор, expiry, relay и worker используют [общий образ](../../deployment.md) с разными командами. Mailpit находится вне продуктовой границы, разворачивается локально.
