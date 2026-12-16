import { useState } from "react"
import { Select } from "antd"
import { Users, MessageCircle, Wallet, Building2, Megaphone, FileInput, ReceiptText } from "lucide-react"
import type { z } from "zod"
import {
    HouseSummary,
    Inquiries,
    MembershipPage,
    InvitationIssued,
    Company,
    Saved,
    AccountSummaryPage,
} from "./api/schemas"
import { useList, useResource, session, command } from "./api/client"
import { Admin } from "./Platform"
import { Import } from "./Import"
import { Reports, Newsroom, Ledger } from "./Documents"
import { Send, Submit, write } from "./Actions"
import { contacts } from "./Resident"
import { State } from "./common"
import { date } from "./format"

function Members({ path }: { path: string }) {
    const result = useList(path + "/memberships", MembershipPage)
    const active = result.data?.filter((m) => !m.revoked_at)
    const [code, setCode] = useState("")
    return (
        <section className="panel stack">
            <h2>Подключённые жильцы</h2>
            {!active?.length || result.error ? (
                <State error={result.error}>{active ? "Пока никто не подключён" : undefined}</State>
            ) : (
                active.map((m) => (
                    <div key={m.id} className="worktop">
                        <span>{m.email}</span>
                        <Submit
                            label="Отключить"
                            primary={false}
                            success=""
                            run={async () => {
                                const last = active.length === 1
                                if (
                                    !confirm(
                                        (last ? "Это последний жилец. " : "") +
                                            "Отключить " +
                                            m.email +
                                            " от счёта?",
                                    )
                                )
                                    return
                                const response = await session.request(
                                    "/v1/memberships/" + m.id + "?confirm_last=" + last,
                                    { method: "DELETE" },
                                )
                                if (!response.ok) throw Error("Не удалось отключить жильца. Обновите список.")
                            }}
                        />
                    </div>
                ))
            )}
            <Submit
                label="Получить код"
                success=""
                run={async (d) => {
                    setCode("")
                    setCode(
                        (await command(path + "/invitations", InvitationIssued, Object.fromEntries(d))).code,
                    )
                }}
            >
                <label>
                    Пригласить жильца
                    <input
                        type="email"
                        placeholder="Электронная почта"
                        name="email"
                        required
                        onChange={() => setCode("")}
                    />
                </label>
            </Submit>
            {code && (
                <div className="token">
                    Передайте жильцу одноразовый код <strong>{code}</strong>
                </div>
            )}
        </section>
    )
}

function Accounts({ house, billing }: { house: string; billing: boolean }) {
    const accounts = useList("houses/" + house + "/accounts", AccountSummaryPage)
    const [selected, set] = useState("")
    const account = accounts.data?.find((a) => a.id === selected) ?? accounts.data?.[0]
    if (!account || accounts.isError)
        return <State error={accounts.error}>{accounts.data ? "В доме пока нет счетов" : undefined}</State>
    const path = "accounts/" + account.id
    return (
        <>
            <Select
                aria-label="Лицевой счёт"
                showSearch={{ optionFilterProp: "label" }}
                size="large"
                options={accounts.data?.map((a) => ({
                    value: a.id,
                    label: "ЛС " + a.number + " · кв. " + a.unit_number,
                }))}
                value={account.id}
                onChange={set}
            />
            {billing ? <Ledger key={path} path={path} /> : <Members key={path} path={path} />}
        </>
    )
}

function Inbox({ path }: { path: string }) {
    const result = useResource(path + "/inquiries", Inquiries)
    const items = result.data?.items
    return (
        <section className="panel">
            <div className="worktop">
                <h2>Обращения</h2>
                <span className="pill">Без ответа · {items?.filter((i) => !i.reply).length ?? 0}</span>
            </div>
            {!items?.length || result.error ? (
                <State error={result.error}>{items ? "Новых обращений пока нет" : undefined}</State>
            ) : (
                items.map((i) => (
                    <article key={i.id} className="letter">
                        <strong>
                            Кв. {i.unit} · ЛС {i.number}
                        </strong>
                        <small>{date(i.created_at, "Asia/Omsk")}</small>
                        <p>{i.body}</p>
                        {i.reply ? (
                            <blockquote>
                                <strong>Ответ · {date(i.answered_at, "Asia/Omsk")}</strong>
                                <p>{i.reply}</p>
                            </blockquote>
                        ) : (
                            <Send path={"inquiries/" + i.id + "/reply"} reply />
                        )}
                    </article>
                ))
            )}
        </section>
    )
}

function ContactForm({ path }: { path: string }) {
    const url = path + "/contact"
    const { data, error } = useResource(url, Company)
    if (!data) return <State error={error} />
    return (
        <section className="panel stack">
            <h2>{data.name}</h2>
            <p>Информация для жильцов всех домов организации.</p>
            <Submit label="Сохранить" run={(d) => write(url, Object.fromEntries(d), Saved, "PUT")}>
                {(Object.keys(contacts) as (keyof typeof contacts)[]).map((k) => (
                    <label key={k}>
                        {contacts[k]}
                        {k === "description" ? (
                            <textarea name={k} defaultValue={data[k]} maxLength={1000} />
                        ) : (
                            <input
                                name={k}
                                type={k === "email" ? "email" : k === "site" ? "url" : "text"}
                                pattern={k === "site" ? "https://.+" : undefined}
                                defaultValue={data[k]}
                                maxLength={250}
                            />
                        )}
                    </label>
                ))}
            </Submit>
        </section>
    )
}

const sections = [
    ["members", "Лицевые счета", Users, "representative"],
    ["inbox", "Обращения", MessageCircle, "representative"],
    ["news", "Объявления", Megaphone, "representative"],
    ["reports", "Расходы дома", Wallet, "representative"],
    ["company", "О компании", Building2, "representative"],
    ["accounts", "Импорт счетов", FileInput, "representative"],
    ["charges", "Начисления", ReceiptText, "specialist"],
    ["import", "Импорт начислений", FileInput, "specialist"],
] as const

export function Workspace({
    operator,
    houses,
}: {
    operator: boolean
    houses: z.infer<typeof HouseSummary>[]
}) {
    const [id, select] = useState("")
    const [tab, set] = useState("")
    if (operator) return <Admin />
    const house = houses.find((h) => h.id === id) ?? houses[0]
    const path = "houses/" + house.id
    const allowed = sections.filter((s) => house.roles.includes(s[3]))
    const active = allowed.find((s) => s[0] === tab)?.[0] ?? allowed[0][0]
    return (
        <div className="workspace">
            <div className="worktop">
                <div>
                    <small>Панель УК и ТСЖ</small>
                    <h1>Управление домом</h1>
                </div>
                <Select
                    aria-label="Дом"
                    size="large"
                    value={house.id}
                    onChange={select}
                    options={houses.map((h) => ({ label: h.address, value: h.id }))}
                />
            </div>
            <div className="columns">
                <aside>
                    {allowed.map(([key, title, Icon]) => (
                        <button key={key} aria-pressed={key === active} onClick={() => set(key)}>
                            <Icon />
                            {title}
                        </button>
                    ))}
                </aside>
                <div className="stack" key={path + active}>
                    {active === "inbox" ? (
                        <Inbox path={path} />
                    ) : active === "news" ? (
                        <Newsroom path={path} />
                    ) : active === "reports" ? (
                        <Reports path={path} />
                    ) : active === "company" ? (
                        <ContactForm path={path} />
                    ) : active === "accounts" || active === "import" ? (
                        <Import house={house.id} accounts={active === "accounts"} />
                    ) : (
                        <Accounts house={house.id} billing={active === "charges"} />
                    )}
                </div>
            </div>
        </div>
    )
}
