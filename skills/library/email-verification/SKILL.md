# Email verification (email-verification)

`POST /api/v1/auth/verify-email/send` emails a code valid 24 h; `POST /api/v1/auth/verify-email` {token} marks the user verified. Gate a feature with `from src.routes.email_verification import is_verified`.
