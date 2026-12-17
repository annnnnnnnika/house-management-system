# Данные кабинетов

[Миграция 0002](../../../backend/src/hms/infrastructure/migrations/versions/0002_portal.py) дополняет [модель доступа](access.md). USER соответствует таблице app_user.

```mermaid
erDiagram
    direction TB
    ORGANIZATION ||--o| CONTACT : describes
    ORGANIZATION ||--o| SUBSCRIPTION : uses
    USER ||--o| PLATFORM_OPERATOR : holds
    USER ||--o{ NOTIFICATION_SEEN : reads
    USER ||--o{ INQUIRY : writes
    USER |o--o{ INQUIRY : answers
    ACCOUNT ||--o{ INQUIRY : concerns
    CONTACT {
        uuid organization_id PK, FK
        text phone
        text email
        text office
        text hours
        text details
        text site
        text description
    }
    SUBSCRIPTION {
        uuid organization_id PK, FK
        int tariff
        boolean enabled
    }
    PLATFORM_OPERATOR {
        uuid user_id PK, FK
    }
    NOTIFICATION_SEEN {
        uuid user_id PK, FK
        text event_key PK
    }
    INQUIRY {
        uuid id PK
        uuid account_id FK
        uuid author FK
        text body
        timestamptz created_at
        text reply
        timestamptz answered_at
        uuid responder FK
    }
```

Обращение связано с домом через счёт. Индекс по `account_id, created_at DESC` поддерживает выборку вопросов. Поля ответа, времени и автора ответа заполняются вместе. Проверка роли выполняется в API.

Ключ отметки прочтения состоит из пользователя и `event_key`. Событие определяется видом записи и её UUID. Отметка не даёт права получить исходную запись. Стоимость подписки вычисляется из тарифа и количества незакрытых счетов, отдельного финансового документа нет.
