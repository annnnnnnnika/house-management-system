import { AccessToken, Problem } from "./schemas.ts"

const sessionKey = "hms.session.generation"
const lockName = "hms.auth.cookie"

export class SessionError extends Error {
  status?: number
  requestId?: string
}

async function send(path: string, init: RequestInit) {
  try {
    return await fetch(path, {
      ...init,
      credentials: "same-origin",
      redirect: "error",
      signal: AbortSignal.timeout(15000)
    })
  } catch (error) {
    throw new SessionError(error instanceof DOMException && error.name === "TimeoutError"
      ? "Время ожидания истекло" : "Нет связи с сервером")
  }
}

async function authenticate(endpoint: "token" | "refresh" | "logout", body?: string) {
  const response = await send("/v1/auth/" + endpoint, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : {},
    body
  })
  if (response.status === 204 && endpoint === "logout") return ""
  const data = await response.json().catch(() => undefined)
  if (!response.ok) {
    const problem = Problem.safeParse(data)
    const error = new SessionError(problem.success ? problem.data.title : "Ошибка прокси")
    error.status = response.status
    error.requestId = problem.success ? problem.data.request_id : response.headers.get("X-Request-Id") ?? undefined
    throw error
  }
  const token = AccessToken.safeParse(data)
  if (!token.success || !token.data.access_token || endpoint === "logout") {
    throw new SessionError("Неверный ответ сервера")
  }
  return token.data.access_token
}

// One instance per tab. Only a random session generation is shared across tabs.
export function createSession(clearCache: () => void) {
  let access = ""
  let refreshing: Promise<string> | undefined
  let generation = localStorage.getItem(sessionKey)

  function reset(next: string | null) {
    access = ""
    refreshing = undefined
    generation = next
    clearCache()
  }

  function sync() {
    const current = localStorage.getItem(sessionKey)
    if (generation !== current) reset(current)
  }

  function check(expected: string | null) {
    sync()
    if (expected !== generation) throw new SessionError("Сеанс изменился")
  }

  function rotate(loggedOut = false) {
    const next = (loggedOut ? "out:" : "in:") + crypto.randomUUID()
    localStorage.setItem(sessionKey, next)
    reset(next)
  }

  async function exclusive<T>(operation: () => Promise<T>): Promise<T> {
    if (!navigator.locks) throw new SessionError("Для входа нужен браузер с Web Locks и HTTPS или localhost")
    return await navigator.locks.request(lockName, operation)
  }

  function refresh(expected: string | null) {
    check(expected)
    if (expected?.startsWith("out:")) {
      const error = new SessionError("Требуется вход")
      error.status = 401
      throw error
    }
    if (!refreshing) {
      const job = exclusive(async () => {
        check(expected)
        try {
          access = await authenticate("refresh")
          return access
        } catch (error) {
          if (error instanceof SessionError && error.status === 401 && access) reset(generation)
          throw error
        }
      }).finally(() => {
        if (refreshing === job) refreshing = undefined
      })
      refreshing = job
    }
    return refreshing
  }

  window.addEventListener("storage", sync)
  return {
    dispose: () => window.removeEventListener("storage", sync),
    login(email: string, password: string) {
      return exclusive(async () => {
        const token = await authenticate("token", JSON.stringify({ email, password }))
        rotate()
        access = token
      })
    },
    logout() {
      const expected = generation
      return exclusive(async () => {
        check(expected)
        try {
          await authenticate("logout")
        } finally {
          rotate(true)
        }
      })
    },
    async request(path: string, init: Omit<RequestInit, "body"> & { body?: string } = {}) {
      const url = new URL(path, location.origin)
      if (url.origin !== location.origin || !url.pathname.startsWith("/v1/") || url.pathname.startsWith("/v1/auth/")) {
        throw new SessionError("Недопустимый адрес API")
      }
      check(generation)
      const expected = generation
      const headers = new Headers(init.headers)
      const run = (token: string) => {
        check(expected)
        headers.set("Authorization", "Bearer " + token)
        return send(url.href, { ...init, headers: new Headers(headers) })
      }
      const used = access || await refresh(expected)
      let response = await run(used)
      check(expected)
      if (response.status === 401) {
        const token = access && access !== used ? access : await refresh(expected)
        response = await run(token)
        check(expected)
      }
      return response
    }
  }
}
