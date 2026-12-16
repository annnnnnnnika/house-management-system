import { useState } from "react"
import type { z } from "zod"
import { Bell } from "lucide-react"
import { Button, Popover } from "antd"
import { useResource, command, cache, message, type Account } from "./api/client"
import { Announcement, Company, Event, Inquiries, ReportDetail, Saved } from "./api/schemas"
import { date, money, month } from "./format"
import { Dialog, State } from "./common"
import { Send } from "./Actions"
import { BillingDialog } from "./Billing"

export type Notice = z.infer<typeof Event>
export const contacts = {
    phone: "Телефон",
    email: "Электронная почта",
    office: "Офис",
    hours: "Часы приёма",
    site: "Сайт",
    details: "Реквизиты",
    description: "О компании",
}

export function About({ id, ask }: { id: string; ask: () => void }) {
    const query = useResource("houses/" + id + "/contact", Company)
    const org = query.data
    if (!org) return <State error={query.error} />
    return (
        <section className="panel">
            <div className="bar">
                <h1>{org.name}</h1>
                <Button type="primary" onClick={ask}>
                    Обратиться
                </Button>
            </div>
            <p>{org.description}</p>
            <dl className="contacts">
                {(Object.keys(contacts) as (keyof typeof contacts)[]).map((k) => {
                    const v = org[k]
                    if (k === "description" || !v) return null
                    const href =
                        k === "phone"
                            ? "tel:" + v.replace(/[^+0-9]/g, "")
                            : k === "email"
                              ? "mailto:" + encodeURIComponent(v)
                              : k === "site" && v.startsWith("https://")
                                ? v
                                : null
                    return (
                        <div key={k}>
                            <dt>{contacts[k]}</dt>
                            <dd>
                                {href ? (
                                    <a href={href} target="_blank" rel="noreferrer">
                                        {v}
                                    </a>
                                ) : (
                                    v
                                )}
                            </dd>
                        </div>
                    )
                })}
            </dl>
        </section>
    )
}

export function Notifications({
    events,
    go,
    accounts,
    error,
}: {
    events: Notice[]
    go: (item: Notice) => void
    accounts: Account[]
    error: unknown
}) {
    const [open, setOpen] = useState(false)
    const [problem, setProblem] = useState("")
    const unread = events.filter((e) => !e.seen)
    async function mark(items: Notice[]) {
        setProblem("")
        try {
            for (let offset = 0; offset < items.length; offset += 500)
                await command("me/seen", Saved, {
                    keys: items.slice(offset, offset + 500).map((e) => e.event_key),
                })
            await cache.invalidateQueries({ queryKey: ["resource", "me/portal"] })
        } catch (err) {
            setProblem(message(err))
        }
    }
    return (
        <Popover
            trigger="click"
            placement="bottomRight"
            open={open}
            onOpenChange={(value) => {
                setOpen(value)
                if (value) void cache.invalidateQueries({ queryKey: ["resource", "me/portal"] })
            }}
            content={
                <div className="feed">
                    <div className="inline">
                        <strong>Уведомления</strong>
                        {!!unread.length && (
                            <button className="text" onClick={() => void mark(unread)}>
                                Прочитать все
                            </button>
                        )}
                    </div>
                    {(problem || error != null) && <p role="alert">{problem || message(error)}</p>}
                    {!events.length && !error && <p>Уведомлений пока нет</p>}
                    {events.map((item) => {
                        const a = accounts.find((a) => a.id === item.account_id)
                        return (
                            <button
                                key={item.event_key}
                                className={item.seen ? "" : "fresh"}
                                onClick={() => {
                                    setOpen(false)
                                    go(item)
                                    if (!item.seen) void mark([item])
                                }}
                            >
                                {item.title}
                                <small>
                                    {date(item.created_at, "Asia/Omsk")} ·{" "}
                                    {item.kind === "news" || item.kind === "report"
                                        ? a?.address
                                        : "кв. " + a?.unit_number}
                                </small>
                            </button>
                        )
                    })}
                </div>
            }
        >
            <button className="bell" aria-label={"Уведомления, непрочитанных " + unread.length}>
                <Bell />
                {!!unread.length && <i />}
            </button>
        </Popover>
    )
}

export function Costs({ report }: { report: z.infer<typeof ReportDetail> }) {
    return (
        <>
            <p className="muted">
                Проценты показывают долю каждой статьи в общих расходах дома за месяц. Суммы указаны для всего
                дома.
            </p>
            <div className="shares" aria-hidden>
                {report.expenses.map((e, i) => (
                    <span
                        key={e.id}
                        style={{
                            width: e.share_basis_points / 100 + "%",
                            background: colors[i % colors.length],
                        }}
                    />
                ))}
            </div>
            <ul className="lines">
                {report.expenses.map((e, i) => (
                    <li key={e.id}>
                        <span>
                            <i className="dot" style={{ background: colors[i % colors.length] }} />
                            {e.category} · {(e.share_basis_points / 100).toLocaleString("ru-RU")}%
                            <small>{e.explanation}</small>
                        </span>
                        <b>{money(e.amount_minor)}</b>
                    </li>
                ))}
            </ul>
            <div className="total">
                Всего <b>{money(report.total_minor)}</b>
            </div>
        </>
    )
}
const colors = ["#cf3329", "#fa7653", "#ffb65c", "#995167", "#653142"]
export function Detail({
    item,
    account,
    close,
}: {
    item: Notice | "ask"
    account: Account
    close: () => void
}) {
    const kind = item === "ask" ? "inquiry" : item.kind
    const id = item === "ask" ? "" : item.target
    const news = useResource(kind === "news" ? "announcements/" + id : undefined, Announcement)
    const report = useResource(kind === "report" ? "reports/" + id : undefined, ReportDetail)
    const path = "accounts/" + account.id + "/inquiries"
    const requests = useResource(kind === "inquiry" ? path : undefined, Inquiries)
    if (kind === "bill" || kind === "attempt")
        return <BillingDialog initial={{ kind, id }} account={account} close={close} />
    if (kind === "news")
        return (
            <Dialog title={news.data?.title ?? "Объявление"} close={close}>
                {news.data ? (
                    <>
                        <small>{date(news.data.published_at, "Asia/Omsk")}</small>
                        <p className="body">{news.data.body}</p>
                    </>
                ) : (
                    <State error={news.error} />
                )}
            </Dialog>
        )
    if (kind === "report")
        return (
            <Dialog
                title={"Расходы дома" + (report.data ? " · " + month(report.data.period) : "")}
                close={close}
            >
                {report.data ? <Costs report={report.data} /> : <State error={report.error} />}
            </Dialog>
        )
    const rows = requests.data?.items.filter((r) => !id || id === r.id)
    return (
        <Dialog title={id ? "Ответ на обращение" : "Обратиться в компанию"} close={close}>
            <p>
                {account.address}, кв. {account.unit_number}
            </p>
            {!id && <Send path={path} />}
            {!rows ? (
                <State error={requests.error} />
            ) : (
                rows.map((r) => (
                    <article className="letter" key={r.id}>
                        <small>
                            {date(r.created_at, "Asia/Omsk")} · {r.reply ? "Получен ответ" : "Отправлено"}
                        </small>
                        <p>{r.body}</p>
                        {r.reply && (
                            <blockquote>
                                <strong>Ответ · {date(r.answered_at, "Asia/Omsk")}</strong>
                                <p>{r.reply}</p>
                            </blockquote>
                        )}
                    </article>
                ))
            )}
        </Dialog>
    )
}
