import { useState } from "react"
import { Button } from "antd"
import { Plus, Building2 } from "lucide-react"
import { useResource } from "./api/client"
import { Platform, Saved } from "./api/schemas"
import { State, Dialog } from "./common"
import { Submit, write } from "./Actions"

function subscription(data: FormData) {
    return { tariff: Number(data.get("tariff")), enabled: data.has("enabled") }
}
function Plan({ tariff = 0, enabled = true }: { tariff?: number; enabled?: boolean }) {
    return (
        <>
            <label>
                Тариф, ₽ за лицевой счёт в месяц
                <input type="number" name="tariff" min={0} max={100000} required defaultValue={tariff} />
            </label>
            <label className="check">
                <input type="checkbox" name="enabled" defaultChecked={enabled} /> Подписка активна
            </label>
        </>
    )
}
export function Admin() {
    const query = useResource("platform", Platform)
    const [selected, select] = useState("")
    const [create, setCreate] = useState(false)
    if (!query.data) return <State error={query.error} />
    const { companies, buildings, staff } = query.data
    const org = companies.find((o) => o.id === selected) ?? companies[0]
    const homes = buildings.filter((h) => h.organization_id === org?.id)
    const count = homes.reduce((n, h) => n + h.accounts, 0)
    const path = "platform/organizations"
    return (
        <div className="workspace">
            <div className="worktop">
                <div>
                    <small>Оператор HMS</small>
                    <h1>Организации</h1>
                </div>
                <Button type="primary" onClick={() => setCreate(true)}>
                    <Plus />
                    Добавить
                </Button>
            </div>
            {create && (
                <Dialog title="Новая организация" close={() => setCreate(false)}>
                    <Submit
                        label="Создать"
                        run={async (data) => {
                            const item = await write(
                                path,
                                { name: data.get("name"), ...subscription(data) },
                                Saved,
                            )
                            select(item.id)
                            setCreate(false)
                        }}
                    >
                        <label>
                            Название
                            <input name="name" required maxLength={200} />
                        </label>
                        <Plan />
                    </Submit>
                </Dialog>
            )}
            <div className="columns">
                <aside>
                    {companies.map((o) => (
                        <button key={o.id} aria-pressed={o === org} onClick={() => select(o.id)}>
                            <Building2 />
                            {o.name}
                        </button>
                    ))}
                </aside>
                {org && (
                    <div className="stack" key={org.id}>
                        <section className="panel">
                            <div className="worktop">
                                <h2>{org.name}</h2>
                                <span className="pill">
                                    {org.enabled ? "Подписка активна" : "Приостановлена"}
                                </span>
                            </div>
                            <div className="metrics">
                                <div>
                                    <small>Домов</small>
                                    {homes.length}
                                </div>
                                <div>
                                    <small>Лицевых счетов</small>
                                    {count}
                                </div>
                                <div>
                                    <small>В месяц</small>
                                    {((org.enabled ? org.tariff : 0) * count).toLocaleString("ru-RU")} ₽
                                </div>
                            </div>
                            <details>
                                <summary>Настроить подписку</summary>
                                <Submit
                                    label="Сохранить"
                                    run={(d) => write(path + "/" + org.id, subscription(d), Saved, "PUT")}
                                >
                                    <Plan {...org} />
                                    <small>Управляет расчётом стоимости. Доступ жильцов сохраняется.</small>
                                </Submit>
                            </details>
                        </section>
                        <section className="panel">
                            <h2>Дома и сотрудники</h2>
                            {homes.map((h) => (
                                <article className="letter" key={h.id}>
                                    <strong>{h.address}</strong>
                                    <small>Лицевых счетов · {h.accounts}</small>
                                    {staff
                                        .filter((s) => s.house_id === h.id)
                                        .map((s) => (
                                            <div className="worktop" key={s.id}>
                                                <div>
                                                    {s.email}
                                                    <small>
                                                        {s.role === "specialist"
                                                            ? "Специалист по начислениям"
                                                            : "Представитель"}
                                                    </small>
                                                </div>
                                                <Submit
                                                    primary={false}
                                                    label="Отозвать"
                                                    run={async () => {
                                                        if (
                                                            confirm(
                                                                "Отозвать доступ сотрудника к этому дому?",
                                                            )
                                                        )
                                                            await write(
                                                                "platform/staff/" + s.id + "/revoke",
                                                                undefined,
                                                                Saved,
                                                            )
                                                    }}
                                                    success=""
                                                />
                                            </div>
                                        ))}
                                    <details>
                                        <summary>Назначить сотрудника</summary>
                                        <Submit
                                            label="Назначить"
                                            reset
                                            run={(d) =>
                                                write(
                                                    "platform/houses/" + h.id + "/staff",
                                                    Object.fromEntries(d),
                                                    Saved,
                                                )
                                            }
                                        >
                                            <label>
                                                Почта зарегистрированного сотрудника
                                                <input name="email" type="email" required />
                                            </label>
                                            <label>
                                                Роль
                                                <select name="role">
                                                    <option value="representative">Представитель</option>
                                                    <option value="specialist">
                                                        Специалист по начислениям
                                                    </option>
                                                </select>
                                            </label>
                                        </Submit>
                                    </details>
                                </article>
                            ))}
                            <details>
                                <summary>Добавить дом</summary>
                                <Submit
                                    label="Добавить дом"
                                    reset
                                    run={(d) =>
                                        write(path + "/" + org.id + "/houses", Object.fromEntries(d), Saved)
                                    }
                                >
                                    <label>
                                        Адрес
                                        <input name="address" required maxLength={250} />
                                    </label>
                                </Submit>
                            </details>
                        </section>
                    </div>
                )}
            </div>
        </div>
    )
}
