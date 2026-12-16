import { expect, test, type Page } from "@playwright/test"

async function login(page: Page, user: string) {
    await page.goto(process.env.HMS_URL ?? "http://localhost:8000")
    await page.getByLabel("Электронная почта").fill(user + "@hms.example")
    await page
        .getByLabel("Пароль", { exact: true })
        .fill(process.env.COMPOSE_DEMO_PASSWORD ?? "hms-demo-local-only")
    await page.getByRole("button", { name: "Войти", exact: true }).click()
    await expect(page.getByRole("button", { name: "Профиль" })).toBeVisible()
}
const click = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).click()

test("раздел сохраняется, уведомление открывает объявление", async ({ page }) => {
    await login(page, "resident")
    await page.getByRole("link", { name: "О компании" }).click()
    await page.getByRole("button", { name: /Сменить счёт/ }).click()
    await page.getByText(/100045822/).click()
    await expect(page.getByRole("heading", { name: "УК Линия Севера" })).toBeVisible()
    await page.getByRole("button", { name: /Уведомления/ }).click()
    await page.getByRole("button", { name: /Уборка снега/ }).click()
    await expect(page.getByRole("dialog")).toContainText("освободите проезд")
    await expect(page).toHaveURL(/#news$/)
})

test("обращение, ответ УК и чтение ответа", async ({ page, browser }) => {
    await login(page, "resident")
    await click(page, "Обратиться")
    await page.getByLabel("Текст обращения").fill("Свет на лестнице")
    await click(page, "Отправить")
    await expect(page.locator(".letter").first()).toContainText("Свет на лестнице")
    const staff = await browser.newPage()
    await login(staff, "representative")
    await click(staff, "Обращения")
    await staff.getByRole("textbox", { name: "Ответ" }).first().fill("Лампу заменили")
    await click(staff, "Ответить")
    await expect(staff.locator("blockquote").first()).toContainText("Лампу заменили")
    await staff.close()
    await page.reload()
    await page.getByRole("button", { name: /Уведомления/ }).click()
    await page
        .getByRole("button", { name: /Ответ на обращение/ })
        .first()
        .click()
    await expect(page.getByRole("dialog")).toContainText("Лампу заменили")
})

test("предпросмотр и импорт счетов, публикация объявления", async ({ page }) => {
    await login(page, "representative")
    await click(page, "Импорт счетов")
    await page.getByLabel("Загрузить файл").setInputFiles({
        name: "accounts.csv",
        mimeType: "text/csv",
        buffer: Buffer.from("Счёт;Квартира\n000073;73"),
    })
    await expect(page.getByText("000073")).toBeVisible()
    await click(page, "Создать счета · 1")
    await expect(page.getByText("Создано счетов · 1")).toBeVisible()
    await click(page, "Объявления")
    await click(page, "Создать")
    await page.getByLabel("Заголовок").fill("Собрание")
    await page.getByLabel("Текст", { exact: true }).fill("Приглашаем в офис")
    await click(page, "Сохранить черновик")
    page.once("dialog", (d) => d.accept())
    await click(page, "Опубликовать")
    await expect(page.locator("article").filter({ hasText: "Собрание" })).toContainText("Опубликовано")
})

test("оператор подключает организацию и дом", async ({ page }) => {
    await login(page, "operator")
    await click(page, "Добавить")
    await page.getByLabel("Название").fill("ТСЖ Уют")
    await click(page, "Создать")
    await expect(page.getByRole("heading", { name: "ТСЖ Уют" })).toBeVisible()
    await page.locator("summary").filter({ hasText: "Добавить дом" }).click()
    await page.getByLabel("Адрес").fill("Омск, ул. Садовая, 7")
    await click(page, "Добавить дом")
    await expect(page.getByText(/Садовая/)).toBeVisible()
})

test("специалист импортирует услуги в черновик и публикует его", async ({ page }) => {
    await login(page, "specialist")
    await click(page, "Импорт начислений")
    await page
        .getByLabel("Загрузить файл")
        .setInputFiles({
            name: "charges.csv",
            mimeType: "text/csv",
            buffer: Buffer.from(
                "Счёт;Период;Услуга;Сумма\n100045821;2026-09;Отопление;120,10\n100045821;2026-09;Свет;14,40",
            ),
        })
    await click(page, "Создать черновики · 1")
    await expect(page.getByText("Создано черновиков · 1")).toBeVisible()
    await click(page, "Начисления")
    await page.getByRole("combobox", { name: "Лицевой счёт" }).fill("100045821")
    await page.locator(".ant-select-item-option-content").filter({ hasText: "100045821" }).click()
    await page.getByLabel("Период начисления").fill("2026-09")
    const row = page.locator("article").filter({ hasText: "Сентябрь" })
    await expect(row).toContainText("134,50")
    page.once("dialog", (d) => d.accept())
    await row.getByRole("button", { name: "Опубликовать" }).click()
    await expect(row).toContainText("К оплате")
})
