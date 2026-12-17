# Sign up, log in, log out (auth-email-password)

Endpoints in `src/routes/auth_routes.py`:
- `POST /api/v1/auth/signup` {email, password} -> 201 {user}; 422 for a bad email or a password under 8 characters; 409 when the email exists.
- `POST /api/v1/auth/login` {email, password} -> 200 {token, user}; 401 with one message for any wrong credential.
- `POST /api/v1/auth/logout` (bearer) -> 204. `GET /api/v1/auth/me` (bearer) -> 200 {user} or 401.
Never return the password hash (`auth.public_user`). Pages call these through `src/static/api.js` when the UI kit is present.
