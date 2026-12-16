import { useState } from "react"
import { Button } from "antd"
import { Plus, Trash2 } from "lucide-react"
import { useList, useResource } from "./api/client"
import {
    ChargeDetail,
    ChargeSummaryPage,
    ReportDetail,
    ReportSummaryPage,
    Announcement,
    AnnouncementPage,
    PaymentPage,
} from "./api/schemas"
import { Submit, write } from "./Actions"
import { date, money, month, statuses } from "./format"
import { Dialog, State } from "./common"

type Kind = "announcements" | "reports" | "charges"
type Entry = {
    id: string
    status: string
    version: number
    period?: string
    total_minor?: number
    revision?: number
    title?: string
    body?: string
    replacement_reason?: string | null
}
type Line = { amount_minor: number; name?: string; category?: string; explanation?: string }
function Editor({ kind, rows, existing }: { kind: Kind; rows: Line[]; existing?: Entry }) {
    const [items, set] = useState(() =>
        (rows.length ? rows : [{ amount_minor: 0 } as Line]).map((row) => ({
            ...row,
            key: crypto.randomUUID(),
        })),
    )
    if (kind === "announcements")
        return (
            <>
                <label>
                    Заголовок
                    <input name="title" defaultValue={existing?.title} maxLength={120} required />
                </label>
                <label>
                    Текст
                    <textarea name="body" rows={6} required maxLength={4000} defaultValue={existing?.body} />
                </label>
            </>
        )
    return (
        <>
            {existing?.period ? (
                <strong>{month(existing.period)}</strong>
            ) : (
                <label>
                    Период
                    <input name="period" type="month" required />
                </label>
            )}
            {items.map((row) => (
                <div className="draft" key={row.key}>
                    <input
                        name="name"
                        aria-label="Статья"
                        placeholder={kind === "reports" ? "Категория" : "Услуга"}
                        required
                        maxLength={150}
                        defaultValue={row.name ?? row.category}
                    />
                    <input
                        name="amount"
                        aria-label="Сумма в рублях"
                        required
                        inputMode="decimal"
                        placeholder="Сумма, ₽"
                        pattern="[0-9]+([.,][0-9]{1,2})?"
                        defaultValue={row.amount_minor ? (row.amount_minor / 100).toFixed(2) : ""}
                    />
                    <button
                        type="button"
                        aria-label="Удалить строку"
                        disabled={items.length === 1}
                        onClick={() => set(items.filter((item) => item !== row))}
                    >
                        <Trash2 />
                    </button>
                    {kind === "reports" && (
                        <input
                            name="explanation"
                            aria-label="Пояснение"
                            maxLength={4000}
                            placeholder="Пояснение"
                            defaultValue={row.explanation}
                        />
                    )}
                </div>
            ))}
            <Button
                disabled={items.length >= (kind === "reports" ? 100 : 50)}
                onClick={() => set([...items, { amount_minor: 0, key: crypto.randomUUID() }])}
            >
                Добавить строку
            </Button>
        </>
    )
}
function Edit({ kind, path, entry, close }: { kind: Kind; path: string; entry?: Entry; close: () => void }) {
    const url = entry ? kind + "/" + entry.id : path + "/" + kind
    const bill = useResource(entry && kind === "charges" ? url : undefined, ChargeDetail)
    const report = useResource(entry && kind === "reports" ? url : undefined, ReportDetail)
    const rows = report.data?.expenses ?? bill.data?.lines
    const editable = !entry || entry.status === "draft"
    return (
        <Dialog title={editable ? "Черновик" : "Подробности"} close={close}>
            {entry && kind !== "announcements" && !rows ? (
                <State error={bill.error ?? report.error} />
            ) : editable ? (
                <Submit
                    label="Сохранить черновик"
                    run={async (data) => {
                        const period = entry ? {} : { period: data.get("period") }
                        const details = data.getAll("name").map((name, i) => {
                            const amount_minor = Math.round(
                                Number(String(data.getAll("amount")[i]).replace(",", ".")) * 100,
                            )
                            if (!Number.isSafeInteger(amount_minor) || amount_minor < 1)
                                throw Error("Укажите положительную сумму в рублях")
                            return kind === "reports"
                                ? { category: name, amount_minor, explanation: data.getAll("explanation")[i] }
                                : { name, amount_minor }
                        })
                        const body =
                            kind === "announcements"
                                ? Object.fromEntries(data)
                                : { ...period, [kind === "reports" ? "expenses" : "lines"]: details }
                        const method = entry ? "PATCH" : "POST"
                        if (kind === "announcements")
                            await write(url, body, Announcement, method, entry?.version)
                        else if (kind === "reports")
                            await write(url, body, ReportDetail, method, entry?.version)
                        else await write(url, body, ChargeDetail, method, entry?.version)
                        close()
                    }}
                >
                    <Editor existing={entry} rows={rows ?? []} kind={kind} />
                </Submit>
            ) : (
                <>
                    <strong>{entry.title ?? month(entry.period!)}</strong>
                    <p className="body">{entry.body ?? entry.replacement_reason}</p>
                    {rows?.map((row) => (
                        <div key={row.id} className="worktop">
                            <div>
                                {"category" in row ? row.category : row.name}
                                {"explanation" in row && <small>{row.explanation}</small>}
                            </div>
                            <b>{money(row.amount_minor)}</b>
                        </div>
                    ))}
                    {kind === "reports" && entry.status === "published" && (
                        <Submit
                            label="Создать новую редакцию"
                            run={async (data) => {
                                await write(url + "/revisions", Object.fromEntries(data), ReportDetail)
                                close()
                            }}
                        >
                            <label>
                                Причина изменения
                                <input name="reason" maxLength={4000} required />
                            </label>
                        </Submit>
                    )}
                </>
            )}
        </Dialog>
    )
}

function Publish({ kind, row }: { kind: Kind; row: Entry }) {
    const [key] = useState(() => crypto.randomUUID())
    const url = kind + "/" + row.id + "/publish"
    return (
        <Submit
            label="Опубликовать"
            run={async () => {
                if (!confirm("Опубликовать запись для жильцов?")) return
                const args = [url, {}] as const
                if (kind === "charges") await write(...args, ChargeDetail, "POST", row.version, key)
                else if (kind === "reports") await write(...args, ReportDetail, "POST", row.version, key)
                else await write(...args, Announcement, "POST", row.version, key)
            }}
            success=""
        />
    )
}

function Records({
    items,
    error,
    kind,
    path,
}: {
    items?: Entry[]
    error: unknown
    kind: Kind
    path: string
}) {
    const [editing, set] = useState<Entry | "new">()
    const [period, choosePeriod] = useState("")
    const [status, chooseStatus] = useState("")
    const filtered = items?.filter(
        (row) => (!period || row.period === period) && (!status || row.status === status),
    )
    const labels: Record<string, string> = {
        ...statuses,
        draft: "Черновик",
        superseded: "Заменён",
        archived: "В архиве",
        published: kind === "charges" ? "К оплате" : "Опубликовано",
    }
    return (
        <section className="panel">
            <div className="worktop">
                <h2>
                    {{ charges: "Начисления", reports: "Расходы дома", announcements: "Объявления" }[kind]}
                </h2>
                <Button type="primary" onClick={() => set("new")}>
                    <Plus />
                    Создать
                </Button>
            </div>
            {kind === "charges" && (
                <div className="filters">
                    <input
                        aria-label="Период начисления"
                        type="month"
                        value={period}
                        onChange={(e) => choosePeriod(e.target.value)}
                    />
                    <select
                        aria-label="Статус начисления"
                        value={status}
                        onChange={(e) => chooseStatus(e.target.value)}
                    >
                        <option value="">Все статусы</option>
                        {["draft", "published", "paid"].map((key) => (
                            <option value={key} key={key}>
                                {labels[key]}
                            </option>
                        ))}
                    </select>
                    {(period || status) && (
                        <Button
                            onClick={() => {
                                choosePeriod("")
                                chooseStatus("")
                            }}
                        >
                            Сбросить фильтр
                        </Button>
                    )}
                </div>
            )}
            {error || !filtered?.length ? (
                <State error={error}>{items ? "Записей пока нет" : undefined}</State>
            ) : (
                filtered.map((row) => (
                    <article key={row.id} className="letter worktop">
                        <div>
                            <strong>{row.title ?? month(row.period!)}</strong>
                            <small>
                                {labels[row.status]}
                                {row.revision ? " · Редакция " + row.revision : ""}
                            </small>
                        </div>
                        {row.total_minor != null && <b>{money(row.total_minor)}</b>}
                        <div className="inline">
                            <Button onClick={() => set(row)}>
                                {row.status === "draft" ? "Изменить" : "Открыть"}
                            </Button>
                            {row.status === "draft" && <Publish key={row.version} kind={kind} row={row} />}
                            {kind === "announcements" && row.status === "published" && (
                                <Submit
                                    label="В архив"
                                    primary={false}
                                    success=""
                                    run={async () => {
                                        if (confirm("Убрать объявление из ленты?"))
                                            await write(
                                                "announcements/" + row.id + "/archive",
                                                {},
                                                Announcement,
                                            )
                                    }}
                                />
                            )}
                        </div>
                    </article>
                ))
            )}
            {editing && (
                <Edit
                    kind={kind}
                    entry={editing === "new" ? undefined : editing}
                    path={path}
                    close={() => set(undefined)}
                />
            )}
        </section>
    )
}
export function Reports({ path }: { path: string }) {
    const result = useList(path + "/reports", ReportSummaryPage)
    return <Records path={path} kind="reports" items={result.data} error={result.error} />
}
export function Newsroom({ path }: { path: string }) {
    const result = useList(path + "/announcements", AnnouncementPage)
    return <Records path={path} kind="announcements" items={result.data} error={result.error} />
}
export function Ledger({ path }: { path: string }) {
    const bills = useList(path + "/charges", ChargeSummaryPage)
    const payments = useList(path + "/payments", PaymentPage)
    return (
        <>
            <Records path={path} kind="charges" items={bills.data} error={bills.error} />
            <section className="panel">
                <h2>Сверка платежей</h2>
                {bills.data && (
                    <p>
                        К оплате по выставленным счетам ·{" "}
                        {money(
                            bills.data.reduce(
                                (sum, c) => sum + (c.status === "published" ? c.balance_minor : 0),
                                0,
                            ),
                        )}
                    </p>
                )}
                {payments.error || !payments.data?.length ? (
                    <State error={payments.error}>{payments.data ? "Платежей пока нет" : undefined}</State>
                ) : (
                    payments.data.map((p) => {
                        const bill = bills.data?.find((b) => b.id === p.charge_id)
                        return (
                            <div key={p.id} className="letter worktop">
                                <div>
                                    {bill && month(bill.period)}
                                    <small>
                                        {date(p.created_at, "Asia/Omsk")} · {statuses[p.status]}
                                    </small>
                                </div>
                                <b>{money(p.amount_minor)}</b>
                            </div>
                        )
                    })
                )}
            </section>
        </>
    )
}
