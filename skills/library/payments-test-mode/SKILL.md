# Payments in test mode (payments-test-mode)

Amounts are integers in minor units (cents). Flow: `POST /api/v1/payments` {amount, currency, description} (+ `Idempotency-Key` header) -> 201 pending; `POST /api/v1/payments/{id}/confirm` {card} -> 200 succeeded or 402 declined. `POST /api/v1/payments/webhook` needs header `X-Signature: hex(HMAC_SHA256(secret, body))`. Never store card numbers: only the last 4 digits.
