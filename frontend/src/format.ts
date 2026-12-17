const rubles = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export function money(amount: number) {
    return rubles.format(amount / 100).replace(/^(\d)(\d{3}),/, "$1 $2,") + " ₽"
}

export function month(period: string) {
    const [year, num] = period.split("-").map(Number)
    const name = new Intl.DateTimeFormat("ru-RU", { month: "long", timeZone: "Asia/Omsk" }).format(
        new Date(Date.UTC(year, num - 1, 1)),
    )
    return name[0].toUpperCase() + name.slice(1) + " " + year
}

export function date(value: string | null, zone: string) {
    if (!value) return ""
    return new Intl.DateTimeFormat("ru-RU", {
        day: "numeric",
        month: "long",
        year: "numeric",
        timeZone: zone,
    })
        .format(new Date(value))
        .replace(/ г\.$/, "")
}
export const statuses: Record<string, string> = {
    paid: "Оплачено",
    published: "К оплате",
    pending: "В обработке",
    succeeded: "Успешно",
    failed: "Не прошёл",
    unknown: "Статус неизвестен",
}
