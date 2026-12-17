import { readFileSync } from "node:fs"
import { expect, test } from "@playwright/test"

test.beforeEach(async ({ page }) => {
    await page.goto("/")
    await page.getByLabel("Электронная почта").fill("resident@hms.example")
    await page
        .getByLabel("Пароль", { exact: true })
        .fill(process.env.COMPOSE_DEMO_PASSWORD ?? "hms-demo-local-only")
    await page.getByRole("button", { name: "Войти" }).click()
    await expect(page.getByRole("button", { name: "Квитанция" })).toBeVisible()
})

test("главная, доступность и выбор счёта", async ({ page }) => {
    const receipt = page.getByRole("button", { name: "Квитанция" })
    await receipt.focus()
    await page.keyboard.press("Enter")
    await expect(page.getByRole("dialog")).toBeVisible()
    await page.keyboard.press("Escape")
    await expect(receipt).toBeFocused()
    await page.evaluate(readFileSync("node_modules/axe-core/axe.min.js", "utf8"))
    for (const width of [1440, 1024, 840, 650, 430, 390, 360]) {
        await page.setViewportSize({ width, height: 844 })
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
        if (width === 360 || width === 1440) {
            const violations = await page.evaluate(async () => {
                const { violations } = await (window as any).axe.run(document, {
                    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
                })
                return violations.map((v: any) => [v.id, v.nodes.map((n: any) => n.target)])
            })
            expect(violations).toEqual([])
        }
    }
    await page.getByRole("button", { name: /Сменить счёт/ }).click()
    await page.getByText(/100045822/).click()
    await expect(page.getByText("Начислений пока нет").first()).toBeVisible()
    await expect(page.getByRole("button", { name: "Обращения", exact: true })).toHaveCount(1)
    await expect(page.getByText("Отопление", { exact: true })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Оплатить" })).toHaveCount(0)
    await page.getByRole("link", { name: "Расходы", exact: true }).click()
    await expect(page.getByText(/Уборка подъезда/)).toBeVisible()
})

test("отказ и двойное подтверждение одной квитанции", async ({ page }) => {
    const pay = page.getByRole("button", { name: "Оплатить", exact: true })
    const dialog = page.getByRole("dialog")
    let starts = 0
    page.on("request", (r) => {
        if (r.method() === "POST" && r.url().endsWith("/payments")) starts++
    })
    await pay.click()
    await expect(dialog.getByText(/Содержание жилья/)).toBeVisible()
    await dialog.getByRole("button", { name: /Подтвердить ·/ }).dblclick()
    await dialog.getByText("Смоделировать отказ").click()
    await expect(dialog.getByRole("status")).toContainText("Отказ")
    expect(starts).toBe(1)
    await page.keyboard.press("Escape")
    await pay.click()
    await dialog.getByRole("button", { name: /Подтвердить ·/ }).click()
    await dialog.getByText("Подтвердить успех").dblclick()
    await expect(dialog.getByRole("status")).toContainText("Успешно")
    await page.reload()
    await expect(page.getByText(/Оплачено за ноябрь/)).toBeVisible()
    await expect(pay).toHaveCount(0)
    expect(starts).toBe(2)
})
