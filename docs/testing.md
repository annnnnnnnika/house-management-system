# Проверка качества HMS

- [Стратегия](testing/strategy.md) описывает уровни и пороги.
- [Проектирование тестов](testing/test-design.md) связывает случаи с требованиями.
- [Метрики и воспроизведение](testing/metrics.md) содержат результаты прогонов.
- [Журнал нестабильности](testing/flaky.md) содержит условия проверок и причины сбоев.
- [Прослеживаемость](traceability.md#доказательства-по-критериям-must) связывает серверные критерии Must с отчётом JUnit.

## Запуск

Выполняйте команды из `backend/`. Для полного набора укажите
`HMS_TEST_DATABASE_URL` с адресом отдельной тестовой PostgreSQL, в которой
роль может создавать схемы. Переменная `HMS_REQUIRE_TEST_DATABASE=1` делает
отсутствие подключения ошибкой прогона.

```sh
uv sync --locked
uv run --locked pytest tests/unit
uv run --locked pytest -m integration
uv run --locked pytest -m contract
uv run --locked pytest -m e2e
uv run --locked pytest --junitxml=tmp/server.xml
python3 ../scripts/check-test-results.py traceability tmp/server.xml
```

Контракт по сети запускается из корня командой `sh scripts/check-api.sh` на
одноразовой БД. Там же запускаются `sh scripts/check-dependencies.sh` и
`sh scripts/check-mutation.sh`. Нагрузочные команды приведены в метриках.

## Клиент и сквозные сценарии

В каталоге frontend с Node.js 24 выполните `npm ci --ignore-scripts`, `npm test` и `npm run build`. Для браузерных тестов запустите [веб-клиент](../README.md) на чистой локальной базе. Установите Chromium через `npx playwright install chromium` или передайте путь в CHROME_BIN. Выполните `npm run e2e`. Если адрес или пароль изменены, передайте HMS_URL и COMPOSE_DEMO_PASSWORD также процессу Playwright.

[Сценарии](../frontend/e2e) изменяют данные. Для повторного прогона нужен отдельный чистый проект. [Проверки API кабинетов](../backend/tests/integration/test_portal.py) покрывают доступ соседа по счёту, единственный ответ, откат импорта, полномочия оператора и отзыв назначения.
