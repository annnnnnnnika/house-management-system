import { useEffect, useState } from "react"
import type { z } from "zod"
import { ArrowLeft, Bell, MessageSquareText, Plus } from "lucide-react"
import { Button, Drawer, Popover } from "antd"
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
                    Написать в компанию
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

async function markSeen(items: string[]) {
    for (let offset = 0; offset < items.length; offset += 500)
        await command("me/seen", Saved, {
            keys: items.slice(offset, offset + 500),
        })
    await cache.invalidateQueries({ queryKey: ["resource", "me/portal"] })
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
            await markSeen(items.map((e) => e.event_key))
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
                                    if (!item.seen && item.kind !== "inquiry") void mark([item])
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
export function Detail({ item, account, close }: { item: Notice; account: Account; close: () => void }) {
    const kind = item.kind
    const id = item.target
    const news = useResource(kind === "news" ? "announcements/" + id : undefined, Announcement)
    const report = useResource(kind === "report" ? "reports/" + id : undefined, ReportDetail)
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
    return null
}

type Inbox = { account: Account; zone: string; events: Notice[]; close: () => void }

export function Requests({ open, view, events, ...props }: Inbox & { open: () => void; view?: string }) {
    const unread = events.filter((e) => e.kind === "inquiry" && e.account_id === props.account.id && !e.seen)
    return (
        <>
            <button
                className="inquiry-button"
                aria-label="Обращения"
                title="Обращения"
                aria-haspopup="dialog"
                aria-expanded={!!view}
                aria-description={unread.length ? "Непрочитанных ответов: " + unread.length : undefined}
                onClick={open}
            >
                <MessageSquareText />
                <span>Обращения</span>
                {!!unread.length && <b>{unread.length}</b>}
            </button>
            {view && <InboxDrawer {...props} events={unread} initial={view} />}
        </>
    )
}

function InboxDrawer({ account, zone, events, close, initial }: Inbox & { initial: string }) {
    const [page, setPage] = useState(initial)
    const [error, setError] = useState("")
    const path = "accounts/" + account.id + "/inquiries"
    const query = useResource(path, Inquiries, 30_000)
    const rows = query.data?.items
    const selected = rows?.find((r) => r.id === page)
    const unreadKey =
        !query.error && selected?.reply ? events.find((e) => e.target === page)?.event_key : undefined
    useEffect(() => {
        setError("")
        if (unreadKey) void markSeen([unreadKey]).catch((err) => setError(message(err)))
    }, [unreadKey])
    const stamp = (value: string | null) =>
        value &&
        new Date(value).toLocaleString("ru-RU", {
            timeZone: zone,
            day: "numeric",
            month: "short",
            year: "numeric",
            hour: "2-digit",
            minute: "2-digit",
        })
    return (
        <Drawer open onClose={close} title="Мои обращения" size={440} className="inbox">
            <p className="inbox-address">
                {account.address}, кв. {account.unit_number}
            </p>
            {page === "list" ? (
                <Button block type="primary" size="large" icon={<Plus />} onClick={() => setPage("new")}>
                    Новое обращение
                </Button>
            ) : (
                <button className="text inline" onClick={() => setPage("list")}>
                    <ArrowLeft />
                    Все обращения
                </button>
            )}
            {error && <p role="alert">{error}</p>}
            {page === "new" ? (
                <section>
                    <h2>Новое обращение</h2>
                    <Send path={path} onSent={setPage} />
                </section>
            ) : !rows || query.error ? (
                <State error={query.error} retry={() => void query.refetch()} />
            ) : page === "list" ? (
                <>
                    {!rows.length && (
                        <p className="inbox-empty">
                            Пока нет обращений. Здесь появятся ваши вопросы и ответы компании.
                        </p>
                    )}
                    {rows.map((r) => (
                        <button key={r.id} className="inbox-row" onClick={() => setPage(r.id)}>
                            <span className="inline">
                                <span className={r.reply ? "answered" : "waiting"}>
                                    {r.reply ? "Получен ответ" : "Ожидает ответа"}
                                </span>
                                {events.some((e) => e.target === r.id) && <strong>Новое</strong>}
                            </span>
                            <span className="excerpt">{r.body}</span>
                            {r.reply && <span className="excerpt muted">Ответ · {r.reply}</span>}
                            <small>{stamp(r.answered_at ?? r.created_at)}</small>
                        </button>
                    ))}
                </>
            ) : selected ? (
                <article aria-live="polite">
                    <div className="bubble question">
                        <strong>Вы</strong>
                        <p>{selected.body}</p>
                        <small>{stamp(selected.created_at)}</small>
                    </div>
                    {selected.reply ? (
                        <div className="bubble">
                            <strong>Ответ компании</strong>
                            <p>{selected.reply}</p>
                            <small>{stamp(selected.answered_at)}</small>
                        </div>
                    ) : (
                        <p className="waiting">Ожидает ответа</p>
                    )}
                </article>
            ) : query.isFetching ? (
                <State />
            ) : (
                <p>Обращение недоступно.</p>
            )}
        </Drawer>
    )
}
