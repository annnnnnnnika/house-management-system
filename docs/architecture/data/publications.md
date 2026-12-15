# Публикации дома

```mermaid
erDiagram
    direction TB
    HOUSE {
        uuid id PK
        timestamptz created_at
    }
    REPORT {
        uuid id PK
        uuid house_id FK
        uuid previous_report_id FK
        date period
        bigint revision
        bigint version
        timestamptz created_at
        timestamptz published_at
        text status
        text replacement_reason
    }
    EXPENSE {
        uuid id PK
        uuid report_id FK
        timestamptz created_at
        text category
        text normalized_category
        text explanation
        bigint amount_minor
    }
    ANNOUNCEMENT {
        uuid id PK
        uuid house_id FK
        timestamptz created_at
        timestamptz published_at
        timestamptz archived_at
        text title
        text body
        text status
        bigint version
    }
    HOUSE ||--o{ REPORT : reports
    REPORT |o--o{ REPORT : precedes
    REPORT ||--o{ EXPENSE : contains
    HOUSE ||--o{ ANNOUNCEMENT : publishes
```

House — ссылка из Access. Уникальна тройка Report(house_id, period, revision). Частичный индекс разрешает одну активную публикацию на дом и период. Expense(report_id, normalized_category) уникален. Предшественник необязателен у первой ревизии и совпадает по дому и периоду у последующих.
