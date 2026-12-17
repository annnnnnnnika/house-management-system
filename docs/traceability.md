# Прослеживаемость требований

Условие проверяется отдельно. При изменении требования обновить его сценарий, источник, решения, реализацию и проверку в том же PR. Когда проверка выполнена, указать команду или путь к тесту и результат. Прочерк означает, что связь ещё предстоит установить.

Для FR-01, FR-02, FR-04 и NFR-02 [клиентские проверки](../frontend/tests) охватывают параллельное обновление сессии, сохранение ключа, недоступность симуляции и неизвестные статусы. [HTTP-тесты](../backend/tests/integration/test_http_api.py) сопоставляют права инициатора, второго жильца и специалиста. Для главной страницы [компонентные проверки](../frontend/src/Billing.test.tsx) охватывают детали суммы и состояние действий. [Playwright](../frontend/e2e/home.spec.ts) проверяет выбор счёта, ширину, доступность, отказ, двойное подтверждение и перезагрузку. Проверки рабочего места сотрудников остаются отдельным этапом.

## Функциональные требования

| Требование | Приоритет | Источник | Критерии | Решение | Код | Проверка | Результат |
|---|---|---|---|---|---|---|---|
| FR-01 | Must | S-01, NFR-03 | FR-01.1–4 | [ADR 0004](adr/0004-authentication-strategy.md) | [access](../backend/src/hms/application/access.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Вход и смена счёта проверены в браузере. |
| FR-02 | Must | S-01, BR-01 | FR-02.1–4 | [ADR 0002](adr/0002-backend-language.md), [ADR 0003](adr/0003-architecture-style.md) | [billing](../backend/src/hms/application/billing.py), [выборки](../backend/src/hms/api/directory.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Проверены квитанция и пустой счёт. |
| FR-03 | Must | S-02, BR-02 | FR-03.1–4 | [ADR 0003](adr/0003-architecture-style.md), [ADR 0005](adr/0005-cache-published-reports.md) | [publications](../backend/src/hms/application/publications.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Проверено чтение расходов после смены квартиры. |
| FR-04 | Must | S-01, S-03, C-01 | FR-04.1–4 | [ADR 0003](adr/0003-architecture-style.md) | [billing](../backend/src/hms/application/billing.py), [истечение](../backend/src/hms/expiry.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Проверены отказ, повтор, двойное нажатие и успех. |
| FR-05 | Should | S-03, FR-04 | FR-05.1–4 | [ADR 0002](adr/0002-backend-language.md), [ADR 0003](adr/0003-architecture-style.md) | [billing](../backend/src/hms/application/billing.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Проверены импорт двух услуг и публикация черновика. |
| FR-06 | Should | S-02 | FR-06.1–4 | [ADR 0003](adr/0003-architecture-style.md), [ADR 0004](adr/0004-authentication-strategy.md) | [publications](../backend/src/hms/application/publications.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Проверены создание и публикация объявления. |
| FR-07 | Should | S-02, FR-01 | FR-07.1–4 | [ADR 0004](adr/0004-authentication-strategy.md) | [access](../backend/src/hms/application/access.py), [выборки](../backend/src/hms/api/directory.py) | [Домен](../backend/tests/unit/test_domain.py), [HTTP](../backend/tests/integration/test_http_api.py) | Выпуск, активация и отзыв покрыты серверными тестами. Полный путь в браузере требует ручной проверки. |
| FR-08 | Should | S-01, S-02 | FR-08.1–3 | [ADR 0008](adr/0008-portal-scope.md) | [API](../backend/src/hms/api/portal.py), [клиент](../frontend/src/main.tsx) | [HTTP](../backend/tests/integration/test_portal.py), [браузер](../frontend/e2e/portal.spec.ts) | Смена счёта и чтение контактов |
| FR-09 | Should | S-01 | FR-09.1–3 | [ADR 0008](adr/0008-portal-scope.md) | [API](../backend/src/hms/api/portal.py), [клиент](../frontend/src/Resident.tsx) | [HTTP](../backend/tests/integration/test_portal.py), [браузер](../frontend/e2e/portal.spec.ts) | Переход к объявлению и личная отметка |
| FR-10 | Should | S-01, S-02 | FR-10.1–3 | [ADR 0008](adr/0008-portal-scope.md) | [API](../backend/src/hms/api/portal.py), [клиент](../frontend/src/Workspace.tsx) | [HTTP](../backend/tests/integration/test_portal.py), [браузер](../frontend/e2e/portal.spec.ts) | Изоляция автора и единственный ответ |
| FR-11 | Should | S-02, S-03 | FR-11.1–4 | [ADR 0008](adr/0008-portal-scope.md) | [API](../backend/src/hms/api/management.py), [клиент](../frontend/src/Import.tsx) | [HTTP](../backend/tests/integration/test_portal.py), [браузер](../frontend/e2e/portal.spec.ts) | Дубликаты, откат пакета и публикация |
| FR-12 | Should | S-07 | FR-12.1–3 | [ADR 0008](adr/0008-portal-scope.md) | [API](../backend/src/hms/api/management.py), [клиент](../frontend/src/Platform.tsx) | [HTTP](../backend/tests/integration/test_portal.py), [браузер](../frontend/e2e/portal.spec.ts) | Дом, подписка, назначение и отзыв прав |

## Требования к качеству

| Требование | Источник | Решение | Код | Проверка | Результат |
|---|---|---|---|---|---|
| NFR-01 | S-05, BR-01 | [ADR 0002](adr/0002-backend-language.md), [ADR 0005](adr/0005-cache-published-reports.md) | [k6](../backend/tests/load/smoke.js) | [Метрики](testing/metrics.md#нагрузка-nfr-01) | См. результаты базового и увеличенного объёмов |
| NFR-02 | S-05, S-01 | [ADR 0004](adr/0004-authentication-strategy.md) | [Сеансы](../backend/src/hms/api/auth.py) | [HTTP](../backend/tests/integration/test_http_api.py) | Проверены срок, вид токена и отзыв refresh |
| NFR-03 | S-01, S-04 | [ADR 0004](adr/0004-authentication-strategy.md), [ADR 0005](adr/0005-cache-published-reports.md) | [Права](../backend/src/hms/application/security.py) | [HTTP](../backend/tests/integration/test_http_api.py) | Проверены чужой счёт и отзыв доступа. Перед чтением Valkey проверяются права и активная ревизия. |
| NFR-04 | S-03, S-05 | [ADR 0003](adr/0003-architecture-style.md) | [ADR 0006](adr/0006-data-access.md) | [Хранилище](../backend/tests/integration/test_postgres.py) | [Доставка](../backend/tests/integration/test_pg_delivery.py) и [проверки Compose](../scripts/check-delivery.py). Проверены [откат и восстановление](../scripts/verify-image.sh). |
| NFR-05 | S-06 | [ADR 0001](adr/0001-record-architecture-decisions.md), [ADR 0002](adr/0002-backend-language.md) | [CI](../.github/workflows/ci.yml) и [сервер](service.md) | Ruff, mypy, pytest, [контроль образа и Trivy](deployment.md) | [Серверный замер](testing/metrics.md#время-обратной-связи-nfr-05). Клиент и Playwright входят в web-contract. Общий замер на целевом оборудовании остаётся открытым. |
| NFR-06 | S-01, BR-01 | [ADR 0007](adr/0007-resident-web.md) | [Интерфейс](../frontend/src/main.tsx) | [Playwright и axe](../frontend/e2e/home.spec.ts) | Главная проверена на ширине 360–1440 px, axe на двух крайних размерах. Полная ручная проверка клавиатурой остаётся открытой. |

## Проектирование ресурсов

| История | Схема и операции |
|---|---|
| FR-01, FR-07 | [Активация](architecture/sequence/activation.md), auth, invitations и memberships |
| FR-02, FR-05 | [Модель начислений](architecture/data/billing.md), charges и history |
| FR-03 | [Публикация](architecture/sequence/publication.md) и [чтение](architecture/sequence/report-read.md), reports и revisions |
| FR-04 | [Попытка оплаты](architecture/sequence/payment.md), payments и simulate |
| FR-06 | [Модель публикаций](architecture/data/publications.md), announcements и archive |
| FR-08, FR-09, FR-10 | [Обращения](architecture/sequence/inquiry.md), contact, portal, seen, inquiries |
| FR-11, FR-12 | [Данные кабинетов](architecture/data/portal.md), import и platform |

См. [каталог операций](api/resources.md) для связи по каждому FR. Для кабинетов используются [маршруты жильца и УК](../backend/src/hms/api/portal.py) и [управление](../backend/src/hms/api/management.py).

## HTTP-адаптер

FR-01–07 доступны через [маршруты FastAPI](../backend/src/hms/api/routes.py) и описаны в [OpenAPI](../openapi.yaml). [HTTP-тесты](../backend/tests/integration/test_http_api.py) проверяют вход, ротацию, чужие ресурсы, повтор оплаты, ревизии и курсоры. Для FR-08–12 используются [тесты кабинетов](../backend/tests/integration/test_portal.py). Результаты замеров и клиентских проверок приведены в [метриках](testing/metrics.md).

## Постоянное хранилище

Для FR-02 и FR-04 подключены [репозитории PostgreSQL](../backend/src/hms/infrastructure/store.py). [Интеграционные тесты](../backend/tests/integration/test_postgres.py) проверяют миграции, повтор seed и гонку оплаты. NFR-04 проверен на уровне PostgreSQL и пересоздания пула. В Compose проверяются остановка брокера, накопление событий, доставка после восстановления и сохранение остатка после рестарта БД.

## Уточнения модели

- FR-03.4 и FR-04.4 уточнены после [моделирования событий](domain/event-storming.md). Ревизия проверяет актуальность предшественника. Истечение попытки фиксируется как отказ с причиной.
- FR-07.2 и FR-01.3 опираются на границу Account. См. [агрегаты](domain/aggregates.md).

## Доказательства по критериям Must

Пути в таблице отсчитываются от `backend/`. CI сверяет каждый идентификатор
с [требованиями](requirements.md) и отчётом JUnit. Для параметризованного
теста должны пройти все случаи. Таблица подтверждает серверную часть критерия.
Выбор периода и счёта в интерфейсе, пустые состояния и навигация проверяются
в [браузерных сценариях](../frontend/e2e).

| Критерий | Тесты |
|---|---|
| FR-01.1 | `tests/unit/test_domain.py::test_registration_normalizes_email_without_granting_rights`, `tests/unit/test_domain.py::test_reissuing_and_redeeming_invitation_never_exposes_clear_code_in_storage` |
| FR-01.2 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http` |
| FR-01.3 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http`, `tests/unit/test_domain.py::test_invitation_expiry_is_exclusive` |
| FR-01.4 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http`, `tests/unit/test_domain.py::test_reissuing_and_redeeming_invitation_never_exposes_clear_code_in_storage`, `tests/unit/test_domain.py::test_registration_rejects_password_length` |
| FR-02.1 | `tests/integration/test_http_api.py::test_charge_summary_and_detail_match_resident_requirements` |
| FR-02.2 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http` |
| FR-02.3 | `tests/integration/test_http_api.py::test_charge_summary_and_detail_match_resident_requirements`, `tests/unit/test_domain.py::test_charge_checks_scope_duplicate_period_and_immutable_lines` |
| FR-02.4 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http`, `tests/integration/test_http_api.py::test_charge_summary_and_detail_match_resident_requirements` |
| FR-03.1 | `tests/unit/test_domain.py::test_only_current_report_is_visible_and_competing_revision_is_rejected`, `tests/integration/test_http_api.py::test_reports_announcements_and_cursor_scope` |
| FR-03.2 | `tests/unit/test_domain.py::test_report_preserves_exact_total_and_limits_publishing`, `tests/integration/test_http_api.py::test_reports_announcements_and_cursor_scope` |
| FR-03.3 | `tests/unit/test_domain.py::test_report_preserves_exact_total_and_limits_publishing`, `tests/unit/test_domain.py::test_only_current_report_is_visible_and_competing_revision_is_rejected` |
| FR-03.4 | `tests/unit/test_domain.py::test_only_current_report_is_visible_and_competing_revision_is_rejected` |
| FR-04.1 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http`, `tests/integration/test_http_api.py::test_charge_summary_and_detail_match_resident_requirements` |
| FR-04.2 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http` |
| FR-04.3 | `tests/e2e/test_resident_journey.py::test_invitation_charge_and_payment_through_http`, `tests/integration/test_postgres.py::test_parallel_payments_serialize_across_postgres_connections`, `tests/integration/test_postgres.py::test_expiry_racing_confirmation_records_one_failure` |
| FR-04.4 | `tests/unit/test_domain.py::test_decline_and_expiry_keep_balance_and_allow_new_attempt`, `tests/integration/test_http_api.py::test_expiry_visible_before_sweep_and_committed_once` |

## Обратная сверка

| Шаг или возможность | Основание |
|---|---|
| Вход и выбор счёта | FR-01, FR-07 |
| Квитанция и расходы | FR-02, FR-03, BR-01 |
| Подтверждение, результат и история | FR-04, FR-05 |
| Публикация отчёта, объявления и начисления | FR-03, FR-06, FR-05 |
| Выбор квартиры, контакты и лента | FR-08, FR-09 |
| Вопрос жильца и ответ представителя | FR-10 |
| Загрузка счетов и услуг | FR-11 |
| Подключение организации и настройка подписки | FR-12 |
| Архив и отзыв | FR-06.4, FR-07.3, NFR-03 |

В пути и карте историй нет действий MVP без источника. Передача показаний остаётся кандидатом на развитие. Домовые чаты, голосования, денежные переводы и прямой обмен с бухгалтерией исключены из проверки поставки.
