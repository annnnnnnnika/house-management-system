# Начисления и попытки оплаты

```mermaid
erDiagram
    direction TB
    ACCOUNT {
        uuid id PK
        timestamptz created_at
    }
    USER {
        uuid id PK
        timestamptz created_at
    }
    CHARGE {
        uuid id PK
        uuid account_id FK
        date period
        timestamptz created_at
        text status
        bigint total_minor
        bigint version
    }
    CHARGE_LINE {
        uuid id PK
        uuid charge_id FK
        timestamptz created_at
        text name
        text normalized_name
        bigint amount_minor
    }
    PAYMENT {
        uuid id PK
        uuid charge_id FK
        uuid actor_id FK
        timestamptz created_at
        timestamptz resolved_at
        text status
        text reason
        bigint amount_minor
        bigint version
    }
    ACCOUNT ||--o{ CHARGE : receives
    CHARGE ||--o{ CHARGE_LINE : contains
    CHARGE ||--o{ PAYMENT : tracks
    USER ||--o{ PAYMENT : initiates
```

Account и User — ссылки из Access. Уникальны Charge(account_id, period) и ChargeLine(charge_id, normalized_name). Частичный уникальный индекс Payment(charge_id) при статусе pending или succeeded. Закрепить положительные суммы, календарную границу Period и переходы согласно [агрегатам](../../domain/aggregates.md).
