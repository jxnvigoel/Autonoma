# Rate limiting (rate-limit)

At the top of a handler: `blocked = limited(handler, "login", 10)`; `if blocked: return blocked`. The limit is per client address and key, per minute (in memory; per process).
