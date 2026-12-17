# Response-time budget (latency-budget)

The test walks `src.web.ROUTES`, calls each GET route that has no path parameter, and asserts it answers in under `BUDGET_SECONDS` (env LATENCY_BUDGET_SECONDS, default 2) and below 500.
