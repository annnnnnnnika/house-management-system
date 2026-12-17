import test from "node:test"
import assert from "node:assert/strict"
import { createSession } from "../src/api/session.ts"

globalThis.location = { origin: "http://localhost:8000" }
globalThis.window = new EventTarget()
const token = value => Response.json({ access_token: value, token_type: "bearer", expires_in: 900 })
const unauthorized = () => new Response(null, { status: 401 })

test.beforeEach(() => {
  const data = new Map()
  globalThis.localStorage = { getItem: key => data.get(key) ?? null, setItem: (key, v) => data.set(key, v) }
  let queue = Promise.resolve()
  Object.defineProperty(navigator, "locks", { configurable: true, value: {
    request(name, operation) {
      assert.equal(name, "hms.auth.cookie")
      const result = queue.then(operation)
      queue = result.catch(() => {})
      return result
    }
  } })
})

test("concurrent 401s share one refresh and retry with the original keys only once", async () => {
  const session = createSession(() => {})
  const calls = []
  let refreshes = 0
  globalThis.fetch = async (url, init) => {
    if (url.endsWith("/token")) return token("first")
    if (url.endsWith("/refresh")) {
      refreshes++
      return token("second")
    }
    calls.push([init.headers.get("Authorization"), init.headers.get("Idempotency-Key"), init.body])
    return unauthorized()
  }
  await session.login("resident", "password")
  const results = await Promise.all(["a", "b"].map(key => session.request("/v1/charges/1/payments", {
    method: "POST", headers: { "Idempotency-Key": key }, body: "{}"
  })))
  assert.deepEqual(results.map(r => r.status), [401, 401])
  assert.equal(refreshes, 1)
  assert.deepEqual(calls, ["first", "second"].flatMap(t => ["a", "b"].map(k => ["Bearer " + t, k, "{}"])))
  session.dispose()
})

test("two tabs rotate the cookie sequentially, logout invalidates other tabs", async () => {
  const first = createSession(() => {})
  let clears = 0
  const second = createSession(() => clears++)
  let active = 0
  let rotations = 0
  globalThis.fetch = async url => {
    if (url.endsWith("/logout")) return new Response(null, { status: 204 })
    if (!url.endsWith("/refresh")) return Response.json({})
    assert.equal(++active, 1)
    await new Promise(resolve => setImmediate(resolve))
    active--
    return token("access-" + ++rotations)
  }
  await Promise.all([first.request("/v1/me"), second.request("/v1/me")])
  assert.equal(rotations, 2)
  await first.logout()
  await assert.rejects(second.request("/v1/me"), /Сеанс изменился/)
  assert.equal(clears, 1)
  first.dispose()
  second.dispose()
})

test("network failure allows explicit recovery, foreign origins are rejected", async () => {
  const session = createSession(() => assert.fail("cache cleared"))
  let calls = 0
  globalThis.fetch = async url => {
    calls++
    if (calls === 1) throw new TypeError("offline")
    return url.endsWith("/refresh") ? token("recovered") : Response.json({})
  }
  await assert.rejects(session.request("https://example.org/v1/me"), /адрес/)
  await assert.rejects(session.request("/v1/me"), /связи/)
  assert.equal((await session.request("/v1/me")).status, 200)
  assert.equal(calls, 3)
  session.dispose()
})

test("unauthenticated bootstrap does not repeatedly remount the app", async () => {
  const session = createSession(() => assert.fail("unexpected cache reset"))
  globalThis.fetch = async () => unauthorized()
  await assert.rejects(session.request("/v1/me"), { status: 401 })
  session.dispose()
})
