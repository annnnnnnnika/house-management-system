# Аудит и доставка

```mermaid
erDiagram
    direction TB
    USER {
        uuid id PK
        timestamptz created_at
    }
    AUDIT_LOG {
        uuid id PK
        uuid actor_id FK
        timestamptz created_at
        text request_id
        text action
        uuid resource_id
        text outcome
    }
    IDEMPOTENCY_RECORD {
        uuid id PK
        uuid actor_id FK
        timestamptz created_at
        timestamptz expires_at
        text operation
        text key
        text fingerprint
        int response_status
        jsonb response_body
    }
    OUTBOX {
        uuid id PK
        timestamptz created_at
        timestamptz delivered_at
        uuid aggregate_id
        bigint aggregate_version
        text event_type
        int schema_version
        jsonb payload
    }
    INBOX {
        uuid id PK
        timestamptz created_at
        uuid event_id
        text consumer
        text status
    }
    USER |o--o{ AUDIT_LOG : performs
    USER ||--o{ IDEMPOTENCY_RECORD : scopes
    OUTBOX ||..o{ INBOX : correlates
```

Связь outbox и inbox логическая по event_id. Наличие обработки не зависит от очистки доставленного outbox. Уникальны IdempotencyRecord(actor_id, operation, key) и Inbox(consumer, event_id). Ответ с ключом не содержит кодов, токенов или защищённых сведений о других жильцах. Аудит системных действий допускает actor_id без значения.
