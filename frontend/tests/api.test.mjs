import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { parse } from "yaml"
import * as schemas from "../src/api/schemas.ts"
import { canPay, canSimulate } from "../src/api/actions.ts"

const api = parse(readFileSync("../openapi.yaml", "utf8"))
const examples = {}
for (const path of Object.values(api.paths)) {
  for (const operation of Object.values(path)) {
    for (const response of Object.values(operation.responses ?? {})) {
      const body = response.content?.["application/json"]
      if (body?.example) {
        const name = body.schema.$ref.split("/").at(-1)
        examples[name] ??= body.example
        test(operation.operationId + " validates " + name, () => {
          schemas[name].parse(body.example)
        })
      }
    }
  }
}

test("unknown status hides financial actions, malformed fields still fail", () => {
  const payment = examples.Payment
  assert.equal(canSimulate(schemas.Payment.parse(payment)), true)
  assert.equal(canSimulate(schemas.Payment.parse({ ...payment, can_simulate: false })), false)
  const future = schemas.PaymentPage.parse({ items: [{ ...payment, status: "new" }], next_cursor: null })
  assert.equal(future.items[0].status, "unknown")
  assert.equal(canSimulate(future.items[0]), false)
  for (const status of [12, null, "", " "]) {
    assert.equal(schemas.Payment.safeParse({ ...payment, status }).success, false)
  }
  assert.equal(schemas.Payment.safeParse({ ...payment, amount_minor: "1" }).success, false)
  const charge = { ...examples.ChargeDetail, status: "published", balance_minor: 1, has_pending_payment: false }
  assert.equal(canPay(schemas.ChargeDetail.parse(charge)), true)
  assert.equal(canPay(schemas.ChargeDetail.parse({ ...charge, status: "new" })), false)
})
