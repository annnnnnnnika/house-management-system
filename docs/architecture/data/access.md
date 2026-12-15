# Дома, счета и доступ

```mermaid
erDiagram
    direction TB
    ORGANIZATION {
        uuid id PK
        timestamptz created_at
        text name
    }
    HOUSE {
        uuid id PK
        uuid organization_id FK
        timestamptz created_at
        text address
        text timezone
    }
    UNIT {
        uuid id PK
        uuid house_id FK
        timestamptz created_at
        text number
    }
    ACCOUNT {
        uuid id PK
        uuid unit_id FK
        uuid organization_id FK
        timestamptz created_at
        text number
        timestamptz closed_at
    }
    USER {
        uuid id PK
        timestamptz created_at
        text normalized_email UK
        text password_hash
        timestamptz disabled_at
    }
    MEMBERSHIP {
        uuid id PK
        uuid user_id FK
        uuid account_id FK
        timestamptz created_at
        timestamptz revoked_at
    }
    INVITATION {
        uuid id PK
        uuid account_id FK
        text token_hash UK
        text normalized_email
        timestamptz created_at
        timestamptz expires_at
        timestamptz used_at
        timestamptz revoked_at
    }
    STAFF_GRANT {
        uuid id PK
        uuid user_id FK
        uuid house_id FK
        timestamptz created_at
        text role
        timestamptz revoked_at
    }
    SESSION {
        uuid id PK
        uuid user_id FK
        uuid family_id
        text refresh_hash UK
        timestamptz created_at
        timestamptz expires_at
        timestamptz replaced_at
        timestamptz revoked_at
    }
    ORGANIZATION ||--o{ HOUSE : manages
    ORGANIZATION ||--o{ ACCOUNT : numbers
    HOUSE ||--o{ UNIT : contains
    UNIT ||--o{ ACCOUNT : has
    ACCOUNT ||--o{ MEMBERSHIP : grants
    USER ||--o{ MEMBERSHIP : holds
    ACCOUNT ||--o{ INVITATION : issues
    USER ||--o{ STAFF_GRANT : holds
    HOUSE ||--o{ STAFF_GRANT : scopes
    USER ||--o{ SESSION : signs_in
```

Уникальные пары Unit(house_id, number) и Account(organization_id, number). Организация счёта совпадает с организацией дома помещения. Один открытый счёт на помещение. Уникальны активные Membership(user_id, account_id), назначения StaffGrant(user_id, house_id, role) и действующее приглашение на пару account_id, normalized_email. При перевыпуске пометить предыдущее непогашенное и неотозванное приглашение отозванным, включая истёкшее. Для ограничения БД использовать предикат по признакам погашения и отзыва, срок проверять отдельно.
