# Forgot password and reset (password-reset)

- `POST /api/v1/auth/password-reset` {email} -> always 202 (no account enumeration). A token valid 30 minutes is emailed (outbox).
- `POST /api/v1/auth/password-reset/confirm` {token, password} -> 204; 400 for an unknown, used or expired token; 422 for a weak password.
Only the token's SHA-256 is stored; a used token cannot be used again; every session of the user ends.
