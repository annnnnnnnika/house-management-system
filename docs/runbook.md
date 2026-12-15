# Проверка доставки и восстановление

Из корня проекта выполнить `docker compose up -d --build`. Дождаться окончания migrate и grants. Проверить `docker compose ps -a`. При первом обновлении существующего тома требуется повторное выполнение grants после миграций. Применяется [локальная выдача прав](../scripts/local-role.sql). Схема outbox и inbox сохраняется.

## Контрольный сценарий

1. В [Swagger UI](http://127.0.0.1:8000/docs) выполнить [сценарий оплаты](api/README.md) для открытой квитанции. Сверить остаток, историю и [письмо в Mailpit](http://127.0.0.1:8025). Почта остаётся внутри Compose.
2. В [RabbitMQ](http://127.0.0.1:15672) открыть Queues and Streams. Локальный вход — `hms` и `hms-local`. Для наблюдения накопления приостановить `docker compose stop worker`, опубликовать новую ревизию отчёта и сверить notify и invalidate. После `docker compose start worker` проверить уменьшение Ready и Unacked.
3. Запросить GET /v1/houses/{id}/reports. Найти ключ через `docker compose exec valkey valkey-cli --scan --pattern 'hms:summary:v1:*'`. Для проверки срока выполнить `docker compose exec valkey valkey-cli TTL '<ключ>'`. После замены отчёта сверить новый report_id даже при остановленном worker.

## Диагностика

```bash
docker compose logs --tail=80 relay worker expiry
docker compose exec database psql -U hms -c "SELECT count(*), now()-min(created_at) AS oldest FROM outbox WHERE delivered_at IS NULL"
docker compose exec database psql -U hms -c "SELECT split_part(consumer, ':', 1),status,count(*) FROM inbox GROUP BY 1,2"
docker compose exec broker rabbitmqctl list_queues name messages_ready messages_unacknowledged
```

| Признак | Действия |
|---|---|
| Растёт возраст старейшей записи | Проверить broker, relay, доступ hms_relay к outbox и привязки hms.events. После восстановления убедиться, что отставание сокращается |
| Событие опубликовано, очередь растёт | Проверить worker, PostgreSQL и права hms_worker. После запуска дождаться обработки. Повторно проводить оплату не требуется |
| Нет письма | Проверить Mailpit, состояние notify.retry.*, notify.dlq, активность привязки и актуальность версии. ignored допустим для утративших актуальность событий |
| В кеше нет записи | Проверить VALKEY_URL и PING. Повторить чтение опубликованного отчёта. При недоступности Valkey сверить итог из БД |
| Недоступна база | /health отвечает за процесс, /ready и операции чтения возвращают 503. Восстановить PostgreSQL с исходным томом и проверить состояние миграций |
| Изменение требуется отменить | Выполнить [локальный откат по digest](deployment.md) с резервной копией и проверкой совместимости схемы. Сохранить недоставленные события для возобновления обработки |

## Проверка отложенной отправки

На одноразовом локальном окружении остановить Mailpit командой `docker compose stop mailpit` и выполнить демо-оплату открытой квитанции. Проверить `docker compose logs worker`. Поле route у события delivery_failed содержит имя очереди, например `notify.retry.5`. Вернуть почту через `docker compose start mailpit` до последнего повтора и сверить письмо. Если исчерпаны все повторы, восстановление почты само по себе запись из DLQ не забирает.

## Безопасный повтор одной записи

В панели RabbitMQ просмотреть начало notify.dlq или invalidate.dlq с возвратом в очередь. Сверить UUID с outbox, проверить consumer, attempt, error, failed_at и статус inbox. Исправить причину. Для повреждённого тела без читаемого UUID требуется отдельный разбор. Не очищать очередь и не удалять отметки inbox.

```bash
docker compose exec worker python -m hms.worker replay notify "$EVENT_ID"
```

Перед запуском присвоить переменной `EVENT_ID` идентификатор события. Для сброса кеша выбрать `invalidate`. Команда проверяет UUID первой записи, публикует её с тем же телом в одну очередь и после подтверждения удаляет исходную запись из DLQ. При несовпадении UUID закрытие канала возвращает запись. Сверить результат по inbox и глубине очереди. При неизвестном результате SMTP проверить стабильный Message-ID перед повтором.

[Автоматический сценарий](../scripts/check-delivery.py) предназначен только для отдельного чистого проекта Compose в CI. Он останавливает сервисы и изменяет демонстрационные данные.
