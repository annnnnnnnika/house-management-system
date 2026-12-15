# Прослеживаемость требований

Условие проверяется отдельно. При изменении требования обновить его сценарий, источник, решения, реализацию и проверку в том же PR. Когда проверка выполнена, указать команду или путь к тесту и результат. Прочерк означает, что связь ещё предстоит установить.

## Функциональные требования

| Требование | Приоритет | Источник | Критерии | Решение | Код | Проверка | Результат |
|---|---|---|---|---|---|---|---|
| FR-01 | Must | S-01, NFR-03 | FR-01.1–4 | [ADR 0004](adr/0004-authentication-strategy.md) | [access](../backend/src/hms/application/access.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |
| FR-02 | Must | S-01, BR-01 | FR-02.1–4 | [ADR 0002](adr/0002-backend-language.md), [ADR 0003](adr/0003-architecture-style.md) | [billing](../backend/src/hms/application/billing.py), [выборки](../backend/src/hms/api/directory.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |
| FR-03 | Must | S-02, BR-02 | FR-03.1–4 | [ADR 0003](adr/0003-architecture-style.md), [ADR 0005](adr/0005-cache-published-reports.md) | [publications](../backend/src/hms/application/publications.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |
| FR-04 | Must | S-01, S-03, C-01 | FR-04.1–4 | [ADR 0003](adr/0003-architecture-style.md) | [billing](../backend/src/hms/application/billing.py), [истечение](../backend/src/hms/expiry.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |
| FR-05 | Should | S-03, FR-04 | FR-05.1–4 | [ADR 0002](adr/0002-backend-language.md), [ADR 0003](adr/0003-architecture-style.md) | [billing](../backend/src/hms/application/billing.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |
| FR-06 | Should | S-02 | FR-06.1–4 | [ADR 0003](adr/0003-architecture-style.md), [ADR 0004](adr/0004-authentication-strategy.md) | [publications](../backend/src/hms/application/publications.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |
| FR-07 | Should | S-02, FR-01 | FR-07.1–4 | [ADR 0004](adr/0004-authentication-strategy.md) | [access](../backend/src/hms/application/access.py), [выборки](../backend/src/hms/api/directory.py) | [Домен](../backend/tests/test_domain.py), [HTTP](../backend/tests/test_http_api.py) | Доступно в API v1. Проверка интерфейса впереди. |

## Требования к качеству

| Требование | Источник | Решение | Код | Проверка | Результат |
|---|---|---|---|---|---|
| NFR-01 | S-05, BR-01 | [ADR 0002](adr/0002-backend-language.md), [ADR 0005](adr/0005-cache-published-reports.md) | — | — | Ожидается |
| NFR-02 | S-05, S-01 | [ADR 0004](adr/0004-authentication-strategy.md) | [Сеансы](../backend/src/hms/api/auth.py) | [HTTP](../backend/tests/test_http_api.py) | Проверены срок, вид токена и отзыв refresh |
| NFR-03 | S-01, S-04 | [ADR 0004](adr/0004-authentication-strategy.md), [ADR 0005](adr/0005-cache-published-reports.md) | [Права](../backend/src/hms/application/security.py) | [HTTP](../backend/tests/test_http_api.py) | Проверены чужой счёт и отзыв доступа. Кеширование впереди. |
| NFR-04 | S-03, S-05 | [ADR 0003](adr/0003-architecture-style.md) | [ADR 0006](adr/0006-data-access.md) | [Хранилище](../backend/tests/test_postgres.py) | Проверено для PostgreSQL. Доставка RabbitMQ впереди. |
| NFR-05 | S-06 | [ADR 0001](adr/0001-record-architecture-decisions.md), [ADR 0002](adr/0002-backend-language.md) | [CI](../.github/workflows/ci.yml) и [сервер](service.md) | Ruff, mypy, pytest и сборка Compose | Порог длительности подлежит замеру |
| NFR-06 | S-01, BR-01 | [Обзор](architecture.md) | — | — | Ожидается |

## Проектирование ресурсов

| История | Схема и операции |
|---|---|
| FR-01, FR-07 | [Активация](architecture/sequence/activation.md), auth, invitations и memberships |
| FR-02, FR-05 | [Модель начислений](architecture/data/billing.md), charges и history |
| FR-03 | [Публикация](architecture/sequence/publication.md) и [чтение](architecture/sequence/report-read.md), reports и revisions |
| FR-04 | [Попытка оплаты](architecture/sequence/payment.md), payments и simulate |
| FR-06 | [Модель публикаций](architecture/data/publications.md), announcements и archive |

См. [каталог операций](api/resources.md) для связи по каждому FR. Колонки кода и результата заполняются после реализации.

## HTTP-адаптер

FR-01–07 доступны через [маршруты FastAPI](../backend/src/hms/api/routes.py) и описаны в [OpenAPI](../openapi.yaml). [HTTP-тесты](../backend/tests/test_http_api.py) проверяют вход, ротацию, чужие ресурсы, повтор оплаты, ревизии и курсоры. Приёмка интерфейса и замер p95 остаются отдельными проверками.

## Постоянное хранилище

Для FR-02 и FR-04 подключены [репозитории PostgreSQL](../backend/src/hms/infrastructure/store.py). [Интеграционные тесты](../backend/tests/test_postgres.py) проверяют миграции, повтор seed и гонку оплаты. NFR-04 проверен на уровне PostgreSQL и пересоздания пула. Доставка RabbitMQ остаётся отдельной проверкой.

## Уточнения модели

- FR-03.4 и FR-04.4 уточнены после [моделирования событий](domain/event-storming.md). Ревизия проверяет актуальность предшественника. Истечение попытки фиксируется как отказ с причиной.
- FR-07.2 и FR-01.3 опираются на границу Account. См. [агрегаты](domain/aggregates.md).

## Критерии без проверок

Прикладные правила FR-01–07 проверяются без HTTP и постоянной БД. Проверки полного сценария и атрибутов качества ожидают реализации адаптеров и интерфейса. BR-01 и BR-02 ожидают контрольного замера. Проверка связей документов не засчитывается как проверка поведения приложения.

## Обратная сверка

| Шаг или возможность | Основание |
|---|---|
| Вход и выбор счёта | FR-01, FR-07 |
| Квитанция и расходы | FR-02, FR-03, BR-01 |
| Подтверждение, результат и история | FR-04, FR-05 |
| Публикация отчёта, объявления и начисления | FR-03, FR-06, FR-05 |
| Архив и отзыв | FR-06.4, FR-07.3, NFR-03 |

В пути и карте историй нет действий MVP без источника. Показания и обращения отмечены кандидатами. Домовые чаты, голосования, денежные переводы и бухгалтерский импорт исключены из проверки поставки.
