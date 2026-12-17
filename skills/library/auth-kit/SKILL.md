# Accounts and sessions (auth-kit)

`src/auth.py` is the only place that touches passwords and tokens.

- Protect an endpoint: `user, denied = authorize(handler)`; `if denied: return denied`. Roles: `authorize(handler, "admin")`.
- Never return the password hash: use `public_user(user)`.
- Tests: `token = auth.token_for_tests()` then send `Authorization: Bearer <token>`.
- Unknown email and wrong password give the same 401 answer (no account enumeration).
