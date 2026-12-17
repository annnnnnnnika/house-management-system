import { useState, useEffect, type ReactNode } from "react"
import { createRoot } from "react-dom/client"
import { QueryClientProvider } from "@tanstack/react-query"
import { Button, ConfigProvider, Dropdown, Select } from "antd"
import ruRU from "antd/locale/ru_RU"
import {
    ArrowRight,
    Building2,
    CalendarDays,
    Check,
    ChevronDown,
    ChevronRight,
    Copy,
    House,
    LogOut,
    MapPin,
    Megaphone,
    Plus,
    ReceiptText,
    UserRound,
    Wallet,
    Clock3,
} from "lucide-react"
import "@fontsource-variable/manrope"
import { cache, session, useList, useResource, type Account } from "./api/client"
import { SessionError } from "./api/session"
import {
    AccountSummaryPage,
    UserSummary,
    Portal,
    HouseSummaryPage,
    ChargeSummaryPage,
    ChargeDetail,
    PaymentPage,
    AnnouncementPage,
    ReportSummaryPage,
    ReportDetail,
    type Announcement,
} from "./api/schemas"
import { month, money, date, statuses } from "./format"
import { type Step, BillingDialog, BillActions, Breakdown, PaymentRow } from "./Billing"
import { State, Logo, Dialog, Login, Activate } from "./common"
import type { z } from "zod"
import { Requests, Notifications, About, Detail, Costs, type Notice } from "./Resident"
import { Workspace } from "./Workspace"
import "./style.css"
import "./portal.css"

const sections = [
    ["home", "Главная", House],
    ["charges", "Начисления", ReceiptText],
    ["expenses", "Расходы дома", Wallet],
    ["history", "История", Clock3],
    ["news", "Объявления", Megaphone],
    ["company", "О компании", Building2],
] as const

function current() {
    return sections.find(([key]) => location.hash === "#" + key)?.[0] ?? "home"
}

function App() {
    const [epoch, change] = useState(0)
    useEffect(() => {
        const update = () => change((x) => x + 1)
        window.addEventListener("hms-session", update)
        return () => window.removeEventListener("hms-session", update)
    }, [])
    return <Cabinet key={epoch} />
}

function Cabinet() {
    const me = useResource("me", UserSummary)
    if (me.isPending) return <State />
    if (me.isError) {
        if (me.error instanceof SessionError && me.error.status === 401)
            return <Login enter={() => void cache.invalidateQueries()} />
        return <State error={me.error} retry={() => void me.refetch()} />
    }
    return <Home email={me.data.email} />
}

function Home({ email }: { email: string }) {
    const accounts = useList("me/accounts", AccountSummaryPage)
    const houses = useList("me/houses", HouseSummaryPage)
    const portal = useResource("me/portal", Portal, accounts.data?.length ? 30_000 : undefined)
    const [popup, show] = useState<Notice | "list" | "new">()
    const [mode, switchMode] = useState<string>()
    const staff = houses.data?.filter((h) => h.roles.some((r) => r !== "resident")) ?? []
    const [chosen, setChosen] = useState("")
    const [adding, setAdding] = useState(false)
    const [section, setSection] = useState(current)
    const [copied, setCopied] = useState(false)
    const [alert, setAlert] = useState("")
    const account = accounts.data?.find((a) => a.id === chosen) ?? accounts.data?.[0]
    useEffect(() => {
        const navigate = () => {
            setSection(current())
            window.scrollTo(0, 0)
        }
        window.addEventListener("hashchange", navigate)
        return () => window.removeEventListener("hashchange", navigate)
    }, [])
    const logout = async () => {
        try {
            await session.logout()
        } catch {
            window.alert("Выполнен локальный выход. Сервер не подтвердил отзыв сессии.")
        }
    }
    const choose = (key: string) => {
        if (key === "add") {
            setAdding(true)
            return
        }
        setCopied(false)
        setAlert("")
        setChosen(key)
        show(undefined)
    }
    const panels = [
        ...(portal.data?.operator ? ["Оператор HMS"] : []),
        ...(staff.length ? ["Управление домом"] : []),
        "Житель",
    ]
    const view = panels.find((x) => x === mode) ?? panels[0]
    const resident = view === "Житель"
    const zone = houses.data?.find((h) => h.id === account?.house_id)?.timezone ?? "Asia/Omsk"
    if ((!accounts.data && !accounts.isError) || houses.isPending || portal.isPending) return <State />
    if (houses.error || (portal.error && !portal.data))
        return <State error={houses.error ?? portal.error} retry={() => void cache.invalidateQueries()} />
    return (
        <>
            <header>
                <div className="wrap toolbar">
                    <a href="#home" aria-label="HMS, главная">
                        <Logo />
                    </a>
                    {resident && account && (
                        <nav aria-label="Разделы">
                            {sections.map(([key, title, Icon]) => (
                                <a
                                    key={key}
                                    href={"#" + key}
                                    aria-current={section === key ? "page" : undefined}
                                >
                                    <Icon />
                                    <span>{title}</span>
                                    <span className="short">
                                        {key === "expenses"
                                            ? "Расходы"
                                            : key === "news"
                                              ? "Новости"
                                              : key === "company"
                                                ? "Компания"
                                                : key === "charges"
                                                  ? "Счета"
                                                  : title}
                                    </span>
                                </a>
                            ))}
                        </nav>
                    )}
                    <div className="tools">
                        {resident && account && (
                            <Notifications
                                events={portal.data?.events ?? []}
                                accounts={accounts.data ?? []}
                                error={portal.error}
                                go={(item) => {
                                    const a = accounts.data?.find((a) => a.id === item.account_id)
                                    if (!a) return
                                    if (!(
                                        a.house_id === account.house_id &&
                                        ["news", "report"].includes(item.kind)
                                    ))
                                        choose(item.account_id)
                                    if (item.kind !== "inquiry")
                                        location.hash = {
                                            news: "news",
                                            report: "expenses",
                                            bill: "charges",
                                            attempt: "history",
                                        }[item.kind]
                                    show(item)
                                }}
                            />
                        )}
                        <Dropdown
                            trigger={["click"]}
                            menu={{
                                items: [
                                    { key: "email", label: email, disabled: true },
                                    ...panels
                                        .filter((p) => p !== view)
                                        .map((p) => ({
                                            key: p,
                                            label: p,
                                            onClick: () => {
                                                show(undefined)
                                                switchMode(p)
                                            },
                                        })),
                                    ...(resident
                                        ? [
                                              {
                                                  key: "account",
                                                  icon: <Plus />,
                                                  label: "Подключить счёт",
                                                  onClick: () => setAdding(true),
                                              },
                                          ]
                                        : []),
                                    { key: "logout", icon: <LogOut />, label: "Выйти", onClick: logout },
                                ],
                            }}
                        >
                            <button className="profile" aria-label="Профиль">
                                <span>
                                    <UserRound />
                                </span>
                                <ChevronDown />
                            </button>
                        </Dropdown>
                    </div>
                </div>
            </header>
            <main className="wrap">
                {!resident ? (
                    <Workspace operator={view === "Оператор HMS"} houses={staff} />
                ) : accounts.isError ? (
                    <State error={accounts.error} retry={() => void accounts.refetch()} />
                ) : !accounts.data ? (
                    <State />
                ) : !account ? (
                    <div className="empty-account">
                        <h1>Подключите лицевой счёт</h1>
                        <Activate done={() => void accounts.refetch()} />
                    </div>
                ) : (
                    <>
                        <div className="context">
                            <Dropdown
                                trigger={["click"]}
                                menu={{
                                    selectedKeys: [account.id],
                                    onClick: ({ key }) => choose(key),
                                    items: [
                                        ...accounts.data.map((a) => ({
                                            key: a.id,
                                            label: a.address + ", кв. " + a.unit_number + " · " + a.number,
                                        })),
                                        { key: "add", icon: <Plus />, label: "Подключить счёт" },
                                    ],
                                }}
                            >
                                <button
                                    className="address"
                                    aria-label={
                                        "Сменить счёт. " + account.address + ", кв. " + account.unit_number
                                    }
                                >
                                    <MapPin />
                                    <span>
                                        {account.address}, кв. {account.unit_number}
                                    </span>
                                    <ChevronDown />
                                </button>
                            </Dropdown>
                            <div className="account-tools">
                                <button
                                    className="copy"
                                    title="Скопировать номер счёта"
                                    onClick={async () => {
                                        try {
                                            await navigator.clipboard.writeText(account.number)
                                            setCopied(true)
                                            setTimeout(() => setCopied(false), 2000)
                                        } catch {
                                            setAlert("Не удалось скопировать номер " + account.number)
                                        }
                                    }}
                                >
                                    <span aria-live="polite">{copied ? "Скопировано" : "Лицевой счёт"}</span>
                                    <b>{account.number}</b>
                                    {copied ? <Check /> : <Copy />}
                                </button>
                            </div>
                        </div>
                        <Requests
                            key={"inquiries-" + account.id}
                            account={account}
                            zone={zone}
                            events={portal.data?.events ?? []}
                            open={() => show("list")}
                            view={
                                typeof popup === "string"
                                    ? popup
                                    : popup?.kind === "inquiry"
                                      ? popup.target
                                      : undefined
                            }
                            close={() => show(undefined)}
                        />
                        {popup && typeof popup !== "string" && popup.kind !== "inquiry" && (
                            <Detail item={popup} account={account} close={() => show(undefined)} />
                        )}
                        {section === "company" && (
                            <div className="single">
                                <About id={account.house_id} ask={() => show("new")} />
                            </div>
                        )}
                        {alert && <p role="alert">{alert}</p>}
                        {section !== "company" && (
                            <Dashboard key={account.id} account={account} section={section} zone={zone} />
                        )}
                    </>
                )}
            </main>
            {adding && (
                <Dialog title="Подключить счёт" close={() => setAdding(false)}>
                    <Activate done={() => setAdding(false)} />
                </Dialog>
            )}
        </>
    )
}

function Panel({
    title,
    href,
    action,
    children,
}: {
    title: string
    href?: string
    action?: ReactNode
    children: ReactNode
}) {
    const Heading = current() === "home" || current() === "charges" ? "h2" : "h1"
    return (
        <section className="panel">
            <div className="bar">
                <Heading>{title}</Heading>
                {action ??
                    (href && (
                        <a href={href} className="text" aria-label={"Все записи. " + title}>
                            Все <ArrowRight />
                        </a>
                    ))}
            </div>
            {children}
        </section>
    )
}

function News({ id, zone, preview }: { id: string; zone: string; preview: boolean }) {
    const news = useList(
        "houses/" + id + "/announcements?status=published",
        AnnouncementPage,
        preview ? 1 : undefined,
    )
    const [item, show] = useState<z.infer<typeof Announcement>>()
    if (news.isError || !news.data?.length)
        return (
            <State error={news.error} retry={news.isPending ? undefined : () => void news.refetch()}>
                {news.data ? "Объявлений пока нет" : undefined}
            </State>
        )
    return (
        <>
            {news.data.slice(0, preview ? 1 : undefined).map((n) => (
                <button className="notice" key={n.id} onClick={() => show(n)}>
                    <span className="notice-icon">
                        <Megaphone />
                    </span>
                    <span>
                        <small>{date(n.published_at, zone)}</small>
                        <strong>{n.title}</strong>
                        <span className="excerpt">{n.body}</span>
                        <span className="text">
                            Подробнее <ChevronRight />
                        </span>
                    </span>
                </button>
            ))}
            {item && (
                <Dialog title={item.title} close={() => show(undefined)}>
                    <small>{date(item.published_at, zone)}</small>
                    <p className="body">{item.body}</p>
                </Dialog>
            )}
        </>
    )
}

function Expenses({ id }: { id: string }) {
    const reports = useList("houses/" + id + "/reports?status=published", ReportSummaryPage)
    const [selected, set] = useState("")
    const report = reports.data?.find((r) => r.id === selected) ?? reports.data?.[0]
    const detail = useResource(report ? "reports/" + report.id : undefined, ReportDetail)
    return (
        <Panel
            title="Расходы дома"
            action={
                report && (
                    <Select
                        aria-label="Период отчёта"
                        value={report.id}
                        options={reports.data?.map((r) => ({ value: r.id, label: month(r.period) }))}
                        onChange={set}
                    />
                )
            }
        >
            {reports.isError || !report ? (
                <State
                    error={reports.error}
                    retry={reports.isPending ? undefined : () => void reports.refetch()}
                >
                    {reports.data ? "Нет опубликованных отчётов" : undefined}
                </State>
            ) : detail.isError || !detail.data ? (
                <State
                    error={detail.error}
                    retry={detail.isError ? () => void detail.refetch() : undefined}
                />
            ) : (
                <Costs report={detail.data} />
            )}
        </Panel>
    )
}

function Dashboard({
    account,
    zone,
    section,
}: {
    account: Account
    zone: string
    section: ReturnType<typeof current>
}) {
    const path = "accounts/" + account.id
    const charges = useList(path + "/charges", ChargeSummaryPage)
    const home = section === "home"
    const history = useList(path + "/payments", PaymentPage, home ? 3 : undefined)
    const [period, select] = useState("")
    const [filter, setFilter] = useState("")
    const [step, open] = useState<Step>()
    const rows = charges.isError ? undefined : charges.data?.filter((c) => c.status !== "draft")
    const charge = rows?.find((c) => c.period === period) ?? rows?.[0]
    const detail = useResource(charge ? "charges/" + charge.id : undefined, ChargeDetail)
    const bill = detail.data
    useEffect(() => {
        open(undefined)
        select("")
        setFilter("")
    }, [section])
    const visible = rows?.filter((row) => !filter || row.period === filter)
    const problem = charges.error || detail.error
    const fallback = (
        <State
            error={problem}
            retry={
                problem || rows?.length === 0
                    ? () => void (charges.isError || !charge ? charges : detail).refetch()
                    : undefined
            }
        >
            {rows?.length === 0 ? "Начислений пока нет" : undefined}
        </State>
    )
    const picker = charge && (
        <Select
            aria-label="Месяц начислений"
            suffix={<ChevronDown />}
            value={charge.period}
            prefix={<CalendarDays />}
            onChange={select}
            options={rows?.map((c) => ({ value: c.period, label: month(c.period) }))}
        />
    )
    const hero = (
        <section className="hero">
            {problem || !bill ? (
                fallback
            ) : (
                <>
                    <h1>
                        {bill.status === "unknown"
                            ? "Статус неизвестен"
                            : bill.status === "paid"
                              ? "Оплачено"
                              : bill.has_pending_payment
                                ? "Платёж в обработке"
                                : "К оплате"}{" "}
                        за {month(bill.period).toLowerCase()}
                    </h1>
                    <div className={"amount" + (bill.total_minor >= 10000000 ? " wide" : "")}>
                        {money(bill.status === "paid" ? bill.total_minor : bill.balance_minor)}
                    </div>
                    <BillActions
                        bill={bill}
                        open={(pay) => open({ kind: pay ? "pay" : "bill", id: bill.id })}
                    />
                </>
            )}
        </section>
    )
    return (
        <>
            {(home || section === "charges") && hero}
            <div className={home && charge && !problem ? "grid" : "single"}>
                {(home || section === "charges") && !!charge && !problem && (
                    <Panel title="Начисления" action={picker}>
                        {bill && !problem ? <Breakdown bill={bill} /> : fallback}
                    </Panel>
                )}
                {section === "charges" && rows && (
                    <Panel title="Квитанции по месяцам">
                        <div className="filters">
                            <input
                                aria-label="Период квитанции"
                                type="month"
                                value={filter}
                                onChange={(e) => setFilter(e.target.value)}
                            />
                            {filter && <Button onClick={() => setFilter("")}>Сбросить фильтр</Button>}
                        </div>
                        {visible?.length ? (
                            visible.map((row) => (
                                <button
                                    className="letter worktop receipt"
                                    key={row.id}
                                    onClick={() => {
                                        select(row.period)
                                        open({ kind: "bill", id: row.id })
                                    }}
                                >
                                    <span>
                                        {month(row.period)}
                                        <small>
                                            {row.has_pending_payment ? "В обработке" : statuses[row.status]}
                                        </small>
                                    </span>
                                    <b>
                                        {money(row.total_minor)} <ChevronRight />
                                    </b>
                                </button>
                            ))
                        ) : (
                            <State>За этот период начислений нет</State>
                        )}
                    </Panel>
                )}
                {(home || section === "news") && (
                    <Panel title="Объявления" href={home ? "#news" : undefined}>
                        <News id={account.house_id} zone={zone} preview={home} />
                    </Panel>
                )}
                {section === "expenses" && <Expenses id={account.house_id} />}
                {(home || section === "history") && (
                    <Panel title="История платежей" href={home ? "#history" : undefined}>
                        {history.isError || !history.data?.length ? (
                            <State
                                error={history.error}
                                retry={history.isPending ? undefined : () => void history.refetch()}
                            >
                                {history.data ? "Платежей пока нет" : undefined}
                            </State>
                        ) : (
                            history.data
                                .slice(0, home ? 3 : undefined)
                                .map((p) => (
                                    <PaymentRow
                                        key={p.id}
                                        payment={p}
                                        period={rows?.find((c) => c.id === p.charge_id)?.period}
                                        when={date(p.created_at, zone)}
                                        show={() => open({ kind: "attempt", id: p.id })}
                                    />
                                ))
                        )}
                    </Panel>
                )}
            </div>
            {step && <BillingDialog initial={step} account={account} close={() => open(undefined)} />}
        </>
    )
}

createRoot(document.getElementById("root")!).render(
    <ConfigProvider
        locale={ruRU}
        theme={{
            token: {
                fontFamily: "'Manrope Variable', sans-serif",
                colorPrimary: "#cf3329",
                borderRadius: 12,
                controlHeightLG: 48,
                colorText: "#231f26",
            },
        }}
    >
        <QueryClientProvider client={cache}>
            <App />
        </QueryClientProvider>
    </ConfigProvider>,
)
