import { useState } from "react"
import { Button } from "antd"
import { Upload } from "lucide-react"
import type { z } from "zod"
import { Preview } from "./api/schemas"
import { cache, command, message } from "./api/client"

async function parseFile(file: File) {
    if (file.size > 2 * 1024 * 1024) throw Error("Файл больше 2 МБ")
    if (/\.xlsx$/i.test(file.name)) {
        const read = (await import("read-excel-file")).default
        return (await read(file)).map((row) => row.map((cell) => String(cell ?? "").trim()))
    }
    if (!/\.csv$/i.test(file.name)) throw Error("Выберите CSV или XLSX")
    const papa = (await import("papaparse")).default
    const parsed = papa.parse<string[]>(await file.text(), { skipEmptyLines: "greedy" })
    if (parsed.errors.length) throw Error("Проверьте разделители и кавычки в CSV")
    return parsed.data.map((row) => row.map((cell) => cell.trim()))
}

export function Import({ house, accounts }: { house: string; accounts: boolean }) {
    const headers = accounts ? ["Счёт", "Квартира"] : ["Счёт", "Период", "Услуга", "Сумма"]
    const sample = accounts ? "000073;73" : "000073;2026-12;Отопление;1200,50"
    const [rows, setRows] = useState<string[][]>([])
    const [preview, setPreview] = useState<z.infer<typeof Preview>>()
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState("")
    const [done, setDone] = useState("")
    async function processBatch(file?: File) {
        setBusy(true)
        setError("")
        setDone("")
        try {
            let batch = rows
            if (file) {
                setPreview(undefined)
                setRows([])
                const [first, ...rest] = await parseFile(file)
                if (!first || first.join(";").toLowerCase() !== headers.join(";").toLowerCase())
                    throw Error("Названия столбцов должны совпадать с шаблоном")
                if (!rest.length || rest.length > 1000)
                    throw Error("В файле должно быть от 1 до 1000 строк данных")
                rest.forEach((row, i) => {
                    if (row.length !== headers.length || row.some((c) => c.length > 150))
                        throw Error("Проверьте столбцы и длину полей в строке " + (i + 2))
                })
                batch = rest
                setRows(rest)
            }
            const result = await command("houses/" + house + "/import", Preview, {
                rows: batch,
                kind: accounts ? "accounts" : "charges",
                commit: !file,
            })
            if (file || result.errors.length) setPreview(result)
            else {
                setPreview(undefined)
                setRows([])
                setDone((accounts ? "Создано счетов" : "Создано черновиков") + " · " + result.count)
                await cache.invalidateQueries()
            }
        } catch (err) {
            setError(err instanceof Error && err.name === "Error" ? err.message : message(err))
        } finally {
            setBusy(false)
        }
    }
    return (
        <section className="panel stack">
            <h2>{accounts ? "Импорт лицевых счетов" : "Импорт начислений"}</h2>
            <p>
                CSV в UTF-8 или Excel (.xlsx) · до 1 000 строк и 2 МБ. Для номеров счетов используйте
                текстовый формат.
                {!accounts && " Суммы в рублях. Услуги одного счёта за месяц попадут в общий черновик."}
            </p>
            <a
                className="text"
                href={
                    "data:text/csv;charset=utf-8," +
                    encodeURIComponent("\ufeff" + headers.join(";") + "\r\n" + sample)
                }
                download={(accounts ? "accounts" : "charges") + ".csv"}
            >
                Скачать шаблон CSV
            </a>
            <label className="upload">
                <Upload />
                Выберите файл
                <input
                    aria-label="Загрузить файл"
                    type="file"
                    accept=".csv,.xlsx"
                    disabled={busy}
                    onChange={(e) => {
                        const file = e.target.files?.[0]
                        if (file) void processBatch(file)
                        e.target.value = ""
                    }}
                />
            </label>
            {error && <p role="alert">{error}</p>}
            {done && <strong role="status">{done}</strong>}
            {preview && (
                <>
                    <strong>Предпросмотр · строк {rows.length}</strong>
                    <div className="scroll">
                        <table>
                            <thead>
                                <tr>
                                    {headers.map((h) => (
                                        <th key={h}>{h}</th>
                                    ))}
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map((r, i) => (
                                    <tr key={i}>
                                        {r.map((v, j) => (
                                            <td key={j}>{v}</td>
                                        ))}
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                    {preview.errors.length ? (
                        <div className="scroll" role="alert">
                            {preview.errors.map((e, i) => (
                                <p key={i}>{e}</p>
                            ))}
                        </div>
                    ) : (
                        <Button type="primary" loading={busy} onClick={() => void processBatch()}>
                            {accounts ? "Создать счета" : "Создать черновики"} · {preview.count}
                        </Button>
                    )}
                </>
            )}
        </section>
    )
}
