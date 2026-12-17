import { QueryClient, useQuery } from "@tanstack/react-query"
import type { z } from "zod"
import { createSession, SessionError } from "./session.ts"
import { Problem, type AccountSummary, type ChargeDetail, type Payment } from "./schemas.ts"

export type Account = z.infer<typeof AccountSummary>
export type Bill = z.infer<typeof ChargeDetail>
export type Attempt = z.infer<typeof Payment>
export const cache = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 0, gcTime: 0 } },
})
export const session = createSession(() => {
    cache.clear()
    window.dispatchEvent(new Event("hms-session"))
})

const problems: Record<string, string> = {
    invalid_grant: "Проверьте почту сотрудника и наличие такой роли в доме",
    invalid_house: "Проверьте организацию и адрес. Возможно, дом уже добавлен",
    invalid_charge_lines: "Проверьте названия и повторы услуг",
    already_answered: "Ответ уже отправлен. Обновите список",
    import_conflict: "Данные изменились во время загрузки. Повторите проверку файла",
    invalid_expense_category: "Проверьте названия и повторы категорий",
    https_required: "Укажите адрес сайта с https://",
}

export async function decode<T>(response: Response, schema: z.ZodType<T>): Promise<T> {
    const body: unknown = await response.json().catch(() => undefined)
    const problem = Problem.safeParse(body)
    const result = schema.safeParse(body)
    if (response.ok && result.success) return result.data
    const error = new SessionError(
        response.ok
            ? "Формат данных изменился"
            : problem.success
              ? (problems[problem.data.type.split(":").at(-1)!] ?? problem.data.title)
              : "Ошибка прокси. Повторите попытку позже",
    )
    error.status = response.status
    error.requestId = problem.success
        ? problem.data.request_id
        : (response.headers.get("X-Request-Id") ?? undefined)
    throw error
}

export function message(error: unknown) {
    if (!(error instanceof SessionError)) return "Не удалось загрузить данные"
    return error.message + (error.requestId ? " · Код запроса " + error.requestId : "")
}

export async function read<T>(path: string, schema: z.ZodType<T>) {
    return decode(await session.request("/v1/" + path), schema)
}

export async function command<T>(path: string, schema: z.ZodType<T>, data?: object, key?: string) {
    const headers = new Headers()
    if (data) headers.set("Content-Type", "application/json")
    if (key) headers.set("Idempotency-Key", key)
    return decode(
        await session.request("/v1/" + path, { method: "POST", headers, body: JSON.stringify(data) }),
        schema,
    )
}

export function useResource<T>(path: string | undefined, schema: z.ZodType<T>, refetchInterval?: number) {
    return useQuery({
        queryKey: ["resource", path],
        enabled: !!path,
        refetchInterval,
        queryFn: () => read(path!, schema),
    })
}

export function useList<T>(
    path: string,
    schema: z.ZodType<{ items: T[]; next_cursor: string | null }>,
    previewLimit?: number,
) {
    return useQuery({
        queryKey: ["list", path, previewLimit],
        queryFn: async ({ signal }) => {
            const items: T[] = []
            let cursor: string | null = null
            do {
                signal.throwIfAborted()
                const args = new URLSearchParams({ limit: String(previewLimit ?? 100) })
                if (cursor) args.set("cursor", cursor)
                const page = await read(path + (path.includes("?") ? "&" : "?") + args, schema)
                items.push(...page.items)
                cursor = page.next_cursor
            } while (cursor && !previewLimit)
            return items
        },
    })
}
