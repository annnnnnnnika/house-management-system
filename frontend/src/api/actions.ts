import type { z } from "zod"
import type { ChargeDetail, Payment } from "./schemas.ts"

export function canPay(charge: z.infer<typeof ChargeDetail>) {
  return charge.status === "published" && charge.balance_minor > 0 && !charge.has_pending_payment
}

export function canSimulate(payment: z.infer<typeof Payment>) {
  return payment.status === "pending" && payment.can_simulate
}
