# Публикация отчёта

```mermaid
sequenceDiagram
  participant W as Web
  participant A as API
  participant D as PostgreSQL
  participant R as Worker
  participant B as RabbitMQ
  W->>A: POST /reports/{id}/publish с ключом и If-Match
  A->>D: Проверить StaffGrant, заблокировать House
  alt Повтор ключа с той же версией
    A-->>W: Сохранённый результат
  else Версия просмотра устарела
    A-->>W: 412 и повторный просмотр
  else FR-03.2 Недопустимые статьи
    A-->>W: 422 с указанием строки
  else FR-03.4 Предшественник устарел
    A-->>W: 409 и предложение перечитать ревизию
  else FR-03.3 Допустимая публикация
    A->>D: Переключить ревизию, записать аудит и ReportPublished, commit
    A-->>W: 200 и активный отчёт
    R->>D: Прочитать outbox после commit
    R->>B: Опубликовать ReportPublished
    B-->>R: Подтверждение брокера
    R->>D: Отметить доставку
  end
```

В БД сохраняется одна активная ревизия. Если RabbitMQ недоступен, relay оставляет событие в outbox, публикация остаётся видимой. Получатели обрабатывают событие через свои очереди.
