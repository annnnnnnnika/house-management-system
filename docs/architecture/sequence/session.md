# Обновление сессии

```mermaid
sequenceDiagram
  participant W as Web
  participant A as API
  participant D as PostgreSQL
  W->>A: POST /auth/refresh с Origin и cookie
  A->>A: Проверить Origin и хеш cookie
  A->>D: Найти запись и заблокировать семейство
  alt Действующая cookie
    A->>D: Пометить старую и создать новую запись
    A-->>W: 200, access JWT и новая cookie
  else Повтор заменённой cookie
    A->>D: Отозвать семейство
    A-->>W: 401
  else Просроченная или отозванная cookie
    A-->>W: 401
  end
```

Срок access — 15 минут. Продление не увеличивает предельный срок семейства. При каждом защищённом запросе сервер проверяет действующую учётную запись и права на запрошенный объект. См. [ADR 0004](../../adr/0004-authentication-strategy.md).
