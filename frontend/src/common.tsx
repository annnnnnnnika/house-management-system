import { useEffect, useState, type ReactNode } from "react"
import { Button, Input, Modal, Spin } from "antd"
import { message, command, decode, session, cache } from "./api/client"
import { UserSummary, Membership } from "./api/schemas"
import { SessionError } from "./api/session"

export function Logo() {
    return (
        <span className="brand">
            <img src="/mark.svg" alt="" width="38" height="38" />
            HMS
        </span>
    )
}

export function State({
    error,
    retry,
    children,
}: {
    error?: unknown
    retry?: () => void
    children?: ReactNode
}) {
    return (
        <div className="state" role="status">
            {error ? message(error) : (children ?? <Spin aria-label="Загрузка" />)}
            {retry && <Button onClick={retry}>{error ? "Повторить" : "Обновить"}</Button>}
        </div>
    )
}

export function Dialog({
    title,
    close,
    children,
}: {
    title: string
    close: () => void
    children: ReactNode
}) {
    // The parent unmounts the dialog immediately, before the close animation finishes.
    const [trigger] = useState(() => document.activeElement)
    useEffect(() => {
        return () => {
            if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus()
        }
    }, [trigger])
    return (
        <Modal open onCancel={close} title={title} footer={null} centered width={530}>
            <div className="dialog">{children}</div>
        </Modal>
    )
}

export function Login({ enter }: { enter: () => void }) {
    const [signUp, setSignUp] = useState(false)
    const [error, setError] = useState("")
    const [busy, setBusy] = useState(false)
    return (
        <main className="entry">
            <Logo />
            <form
                onSubmit={async (e) => {
                    e.preventDefault()
                    const form = new FormData(e.currentTarget)
                    const email = String(form.get("email")).trim(),
                        password = String(form.get("password"))
                    setBusy(true)
                    setError("")
                    try {
                        if (signUp) {
                            const response = await fetch("/v1/auth/register", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ email, password }),
                                signal: AbortSignal.timeout(15000),
                            })
                            await decode(response, UserSummary)
                            setSignUp(false)
                        }
                        await session.login(email, password)
                        enter()
                    } catch (err) {
                        setError(
                            err instanceof SessionError && err.status === 401
                                ? "Проверьте почту и пароль"
                                : message(err),
                        )
                    } finally {
                        setBusy(false)
                    }
                }}
            >
                <h1>{signUp ? "Регистрация" : "Вход в кабинет"}</h1>
                <label>
                    Электронная почта
                    <Input size="large" name="email" type="email" autoComplete="username" required />
                </label>
                <label>
                    Пароль
                    <Input.Password
                        size="large"
                        name="password"
                        autoComplete={signUp ? "new-password" : "current-password"}
                        minLength={signUp ? 12 : undefined}
                        maxLength={128}
                        required
                    />
                </label>
                {signUp && <small>От 12 до 128 символов</small>}
                {error && <span role="alert">{error}</span>}
                <Button size="large" loading={busy} type="primary" htmlType="submit">
                    {signUp ? "Создать аккаунт" : "Войти"}
                </Button>
                <button
                    className="text"
                    disabled={busy}
                    type="button"
                    onClick={() => {
                        setSignUp(!signUp)
                        setError("")
                    }}
                >
                    {signUp ? "Вернуться ко входу" : "Зарегистрироваться"}
                </button>
            </form>
        </main>
    )
}

export function Activate({ done }: { done: () => void }) {
    const [error, setError] = useState("")
    const [busy, setBusy] = useState(false)
    return (
        <form
            className="activate"
            onSubmit={async (e) => {
                e.preventDefault()
                const code = String(new FormData(e.currentTarget).get("code")).trim()
                setBusy(true)
                try {
                    await command("invitations/redeem", Membership, { code })
                    await cache.invalidateQueries()
                    done()
                } catch {
                    setError("Не удалось подключить счёт. Проверьте код и повторите попытку.")
                } finally {
                    setBusy(false)
                }
            }}
        >
            <label>
                Код приглашения от УК или ТСЖ
                <Input size="large" name="code" required />
            </label>
            {error && <span role="alert">{error}</span>}
            <Button htmlType="submit" type="primary" size="large" loading={busy}>
                Подключить счёт
            </Button>
        </form>
    )
}
