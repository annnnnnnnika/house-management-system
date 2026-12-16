// @vitest-environment jsdom
import { render, screen, cleanup } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import { Breakdown, BillActions, PaymentRow } from "./Billing"
import { State } from "./common"
import { money, month, date } from "./format"
import { SessionError } from "./api/session"
import type { Bill, Attempt } from "./api/client"

const bill: Bill = {
    id: "bill",
    account_id: "account",
    total_minor: 160050,
    balance_minor: 160050,
    period: "2025-02",
    version: 1,
    status: "published",
    has_pending_payment: false,
    lines: [
        { id: "1", name: "Отопление", amount_minor: 125000 },
        { id: "2", name: "Содержание жилья", amount_minor: 35050 },
    ],
}
const payment: Attempt = {
    id: "test",
    charge_id: bill.id,
    status: "succeeded",
    can_simulate: false,
    amount_minor: 160050,
    created_at: "2025-01-31T18:01:00Z",
    reason: null,
}
afterEach(cleanup)

test("строки и итог квитанции доступны без диаграммы", () => {
    render(<Breakdown bill={bill} />)
    expect(screen.getAllByRole("listitem")).toHaveLength(2)
    expect(screen.getByText("1 600,50 ₽")).toBeTruthy()
    expect(screen.getByText("Отопление")).toBeTruthy()
})
test.each(["unknown", "paid", "draft"] as const)("нет оплаты при статусе %s", (status) => {
    render(<BillActions bill={{ ...bill, status }} open={vi.fn()} />)
    expect(screen.queryByRole("button", { name: "Оплатить" })).toBeNull()
    expect(screen.getByRole("button", { name: "Квитанция" })).toBeTruthy()
})
test("при активной попытке доступна история", () => {
    render(<BillActions bill={{ ...bill, has_pending_payment: true }} open={vi.fn()} />)
    expect(screen.getByRole("link", { name: "Проверить статус" }).getAttribute("href")).toBe("#history")
    expect(screen.queryByRole("button", { name: "Оплатить" })).toBeNull()
})
test("нулевой остаток не оплачивается", () => {
    render(<BillActions bill={{ ...bill, balance_minor: 0 }} open={vi.fn()} />)
    expect(screen.queryByRole("button", { name: "Оплатить" })).toBeNull()
})
test.each([
    ["Оплатить", true],
    ["Квитанция", false],
] as const)("%s открывает нужное действие с клавиатуры", async (name, pay) => {
    const user = userEvent.setup()
    const open = vi.fn()
    render(<BillActions bill={bill} open={open} />)
    screen.getByRole("button", { name }).focus()
    await user.keyboard("{Enter}")
    expect(open).toHaveBeenCalledWith(pay)
})
test.each([
    ["succeeded", "Успешно"],
    ["failed", "Не прошёл"],
    ["pending", "В обработке"],
    ["unknown", "Статус неизвестен"],
] as const)("статус %s читается текстом", async (status, label) => {
    const show = vi.fn()
    render(<PaymentRow payment={{ ...payment, status }} when="Сегодня" show={show} />)
    await userEvent.click(screen.getByRole("button", { name: new RegExp(label) }))
    expect(show).toHaveBeenCalledOnce()
})
test("при загрузке доступен индикатор", () => {
    render(<State />)
    expect(screen.getByRole("status")).toBeTruthy()
})
test("пустой список можно обновить", async () => {
    const retry = vi.fn()
    render(<State retry={retry}>Начислений пока нет</State>)
    await userEvent.click(screen.getByRole("button", { name: "Обновить" }))
    expect(retry).toHaveBeenCalledOnce()
})
test("ошибка содержит идентификатор запроса и повтор", async () => {
    const retry = vi.fn()
    const error = new SessionError("Ошибка")
    error.requestId = "case-42"
    render(<State error={error} retry={retry} />)
    expect(screen.getByText(/case-42/)).toBeTruthy()
    await userEvent.click(screen.getByRole("button", { name: "Повторить" }))
    expect(retry).toHaveBeenCalledOnce()
})
test("локальные периоды не сдвигаются на границе месяца", () => {
    expect(month("2025-02")).toBe("Февраль 2025")
    expect(date(payment.created_at, "Asia/Omsk")).toBe("1 февраля 2025")
    expect(money(1)).toBe("0,01 ₽")
})
