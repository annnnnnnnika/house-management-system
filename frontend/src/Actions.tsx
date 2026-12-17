import { useState, type ReactNode } from "react"
import { Button } from "antd"
import { cache, decode, message, session } from "./api/client"
import { Saved } from "./api/schemas"
import { SessionError } from "./api/session"
import type { z } from "zod"

export async function write<T>(
    path: string,
    body: object | undefined,
    schema: z.ZodType<T>,
    method = "POST",
    version?: number,
    key?: string,
) {
    const headers = new Headers()
    if (body) headers.set("Content-Type", "application/json")
    if (version) headers.set("If-Match", '"' + version + '"')
    if (key) headers.set("Idempotency-Key", key)
    return decode(
        await session.request("/v1/" + path, { method, headers, body: JSON.stringify(body) }),
        schema,
    )
}

export function Submit({
    label,
    run,
    children,
    primary = true,
    success = "Сохранено",
    reset = false,
}: {
    label: string
    run: (data: FormData) => Promise<unknown>
    children?: ReactNode
    primary?: boolean
    success?: string
    reset?: boolean
}) {
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState("")
    const [done, setDone] = useState(false)
    return (
        <form
            className="fields"
            onChange={() => setDone(false)}
            onSubmit={async (e) => {
                e.preventDefault()
                if (busy) return
                const form = e.currentTarget
                setBusy(true)
                setError("")
                setDone(false)
                try {
                    await run(new FormData(form))
                    if (reset) form.reset()
                    setDone(true)
                    await cache.invalidateQueries()
                } catch (err) {
                    setError(
                        err instanceof SessionError
                            ? err.status === 412
                                ? "Запись изменилась. Обновите страницу."
                                : message(err)
                            : err instanceof Error
                              ? err.message
                              : "Не удалось сохранить",
                    )
                } finally {
                    setBusy(false)
                }
            }}
        >
            <fieldset disabled={busy}>{children}</fieldset>
            <div className="inline">
                <Button loading={busy} type={primary ? "primary" : "default"} htmlType="submit">
                    {label}
                </Button>
                {done && success && <small role="status">{success}</small>}
            </div>
            {error && <p role="alert">{error}</p>}
        </form>
    )
}

export function Send({
    path,
    reply = false,
    onSent,
}: {
    path: string
    reply?: boolean
    onSent?: (id: string) => void
}) {
    return (
        <Submit
            label={reply ? "Ответить" : "Отправить"}
            reset
            success="Отправлено"
            run={async (data) => {
                const saved = await write(path, { body: data.get("body") }, Saved)
                onSent?.(saved.id)
            }}
        >
            <textarea
                name="body"
                aria-label={reply ? "Ответ" : "Текст обращения"}
                placeholder={reply ? "Напишите ответ" : "Опишите вопрос или проблему"}
                required
                rows={3}
                maxLength={2000}
            />
        </Submit>
    )
}
