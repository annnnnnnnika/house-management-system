import { useState } from "react"
import { Button } from "antd"
import { CheckCircle2, CreditCard, ReceiptText, ChevronRight } from "lucide-react"
import { useQuery } from "@tanstack/react-query"
import { canPay, canSimulate } from "./api/actions"
import { Payment, ChargeDetail } from "./api/schemas"
import {
    cache,
    command,
    read,
    message,
    useResource,
    type Bill,
    type Account,
    type Attempt,
} from "./api/client"
import { SessionError } from "./api/session"
import { money, month, statuses } from "./format"
import { State, Dialog } from "./common"

const colors = ["#eb4638", "#ff9254", "#822743", "#ef7894", "#a34726", "#e2b544"]

export function Breakdown({ bill }: { bill: Bill }) {
    const size = 164,
        radius = 70
    let offset = 0
    return (
        <div className="breakdown">
            <div className="donut">
                <svg aria-hidden="true" viewBox={"0 0 " + size + " " + size}>
                    {bill.lines.map((line, i) => {
                        const share = (line.amount_minor / bill.total_minor) * 100
                        const gap = bill.lines.length === 1 ? 0 : Math.min(share * 0.12, 0.72)
                        const start = offset
                        offset += share
                        return (
                            <circle
                                key={line.id}
                                cx="82"
                                cy="82"
                                r={radius}
                                pathLength="100"
                                fill="none"
                                stroke={colors[i % colors.length]}
                                strokeWidth="21"
                                strokeDasharray={String(share - gap) + " 100"}
                                strokeDashoffset={-start}
                                transform="rotate(-90 82 82)"
                            />
                        )
                    })}
                </svg>
                <span>
                    Всего
                    <strong className={bill.total_minor >= 10000000 ? "wide" : ""}>
                        {money(bill.total_minor)}
                    </strong>
                </span>
            </div>
            <ul className="lines">
                {bill.lines.map((line, i) => (
                    <li key={line.id}>
                        <i style={{ background: colors[i % colors.length] }} />
                        {line.name}
                        <b>{money(line.amount_minor)}</b>
                    </li>
                ))}
            </ul>
        </div>
    )
}

export function BillActions({ bill, open }: { bill: Bill; open: (pay: boolean) => void }) {
    return (
        <div className="actions">
            {canPay(bill) && (
                <Button size="large" type="primary" icon={<CreditCard />} onClick={() => open(true)}>
                    Оплатить
                </Button>
            )}
            {bill.has_pending_payment && bill.status === "published" && (
                <a className="check-pay" href="#history">
                    Проверить статус
                </a>
            )}
            <Button size="large" icon={<ReceiptText />} onClick={() => open(false)}>
                Квитанция
            </Button>
        </div>
    )
}

export type Step = { kind: "bill" | "pay"; id: string } | { kind: "attempt"; id: string }

export function BillingDialog({
    initial,
    account,
    close,
}: {
    initial: Step
    account: Account
    close: () => void
}) {
    const [step, setStep] = useState(initial)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState("")
    const [uncertain, setUncertain] = useState(false)
    const [key] = useState(() => crypto.randomUUID())
    const payment = useResource(step.kind === "attempt" ? "payments/" + step.id : undefined, Payment)
    const billId = step.kind === "attempt" ? payment.data?.charge_id : step.id
    const bill = useQuery({
        queryKey: ["receipt", account.id, billId],
        enabled: !!billId,
        queryFn: async () => {
            const detail = await read("charges/" + billId, ChargeDetail)
            if (detail.account_id !== account.id) throw new SessionError("Счёт изменился")
            return detail
        },
    })
    const b = bill.data,
        p = payment.data
    const begin = async (outcome?: "succeeded" | "failed") => {
        if (busy || !b) return
        setBusy(true)
        setError("")
        try {
            const result =
                outcome && p
                    ? await command("payments/" + p.id + "/simulate", Payment, { outcome })
                    : await command("charges/" + b.id + "/payments", Payment, undefined, key)
            setStep({ kind: "attempt", id: result.id })
            setUncertain(false)
            await cache.invalidateQueries()
        } catch (err) {
            setError(message(err))
            setUncertain(
                !(err instanceof SessionError && err.status && err.status >= 400 && err.status < 500),
            )
            void cache.invalidateQueries()
        } finally {
            setBusy(false)
        }
    }
    const lookup = async () => {
        if (!p) return begin()
        const result = await payment.refetch()
        if (result.isSuccess) {
            setError("")
            setUncertain(false)
            void cache.invalidateQueries()
        }
    }
    const go = (id: string) => setStep({ kind: "attempt", id })
    return (
        <Dialog
            title={
                step.kind === "attempt"
                    ? "Демо-платёж"
                    : step.kind === "pay"
                      ? "Подтверждение оплаты"
                      : "Квитанция"
            }
            close={() => {
                if (!busy) close()
            }}
        >
            {payment.isError || bill.isError ? (
                <State
                    error={payment.error || bill.error}
                    retry={() => void (payment.isError ? payment : bill).refetch()}
                />
            ) : !b || (step.kind === "attempt" && !p) ? (
                <State />
            ) : (
                <>
                    <p>
                        {account.address}, кв. {account.unit_number}
                        <br />
                        Лицевой счёт {account.number} · {month(b.period)}
                    </p>
                    <ul className="lines">
                        {b.lines.map((line) => (
                            <li key={line.id}>
                                {line.name}
                                <b>{money(line.amount_minor)}</b>
                            </li>
                        ))}
                    </ul>
                    <div className="total">
                        Итого <b>{money(b.total_minor)}</b>
                    </div>
                    {p ? (
                        <>
                            <p role="status">
                                {statuses[p.status]} · {money(p.amount_minor)}
                                {p.reason === "expired"
                                    ? " · Время истекло"
                                    : p.reason === "declined"
                                      ? " · Отказ"
                                      : ""}
                            </p>
                            <small>Номер операции {p.id}</small>
                            {canSimulate(p) && b.status === "published" && !uncertain && (
                                <>
                                    <p>Выберите результат демо-оплаты. Деньги не списываются.</p>
                                    <Button type="primary" loading={busy} onClick={() => begin("succeeded")}>
                                        Подтвердить успех
                                    </Button>
                                    <Button disabled={busy} onClick={() => begin("failed")}>
                                        Смоделировать отказ
                                    </Button>
                                </>
                            )}
                            {p.status === "pending" && !canSimulate(p) && !uncertain && (
                                <Button onClick={lookup}>Проверить статус</Button>
                            )}
                        </>
                    ) : (
                        <>
                            {b.successful_payment_id && b.status === "paid" && (
                                <button className="text" onClick={() => go(b.successful_payment_id!)}>
                                    <CheckCircle2 /> Оплачено <ChevronRight />
                                </button>
                            )}
                            {canPay(b) && !uncertain && (
                                <>
                                    <p>Демо-оплата без списания денег</p>
                                    <Button
                                        type="primary"
                                        size="large"
                                        loading={busy}
                                        onClick={() => begin()}
                                    >
                                        Подтвердить · {money(b.balance_minor)}
                                    </Button>
                                </>
                            )}
                            {b.has_pending_payment && !uncertain && (
                                <a href="#history" onClick={close}>
                                    Проверить статус в истории
                                </a>
                            )}
                            {b.status === "unknown" && <p>Обновите данные для уточнения статуса</p>}
                        </>
                    )}
                    {error && <span role="alert">{error}</span>}
                    {uncertain && (
                        <Button loading={busy} onClick={lookup}>
                            Проверить статус
                        </Button>
                    )}
                </>
            )}
        </Dialog>
    )
}

export function PaymentRow({
    payment,
    period,
    when,
    show,
}: {
    payment: Attempt
    period?: string
    when: string
    show: () => void
}) {
    return (
        <button className="payment-row" onClick={show}>
            <span className="icon">
                <CreditCard />
            </span>
            <span className="row-title">
                Оплата ЖКУ{period ? " · " + month(period) : ""}
                <small>{when}</small>
            </span>
            <span className={"status " + payment.status}>{statuses[payment.status]}</span>
            <b>{money(payment.amount_minor)}</b>
            <ChevronRight />
        </button>
    )
}
