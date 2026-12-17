# Sign-in page: users sign up, log in and log out (mined from story ST-016)

A developer built this for a past project; start from it and adapt names, tables and fields to this story.

## src/routes/auth.py
```
"""Sign up, log in, log out and current user (ST-016, fixed for Q-008).

Passwords are stored as "<salt>$<pbkdf2 hash>" using src.auth.hash_password / verify_password; sessions live in
tbl_session (src.auth.create_session / verify_session), the table every protected endpoint checks.
"""
import re
import secrets
from contextlib import closing

from src import db
from src.auth import create_session, hash_password, verify_password, verify_session
from src.web import bearer_token, problem, require, route

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
INVALID = (401, "Invalid credentials")


def _public(row):
    return {"user_id": row["user_id"], "email": row["email"], "role": row["role"]}


def get_user_by_email(email: str):
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT user_id, email, password_hash, role FROM tbl_user WHERE email = ?",
                           (email.strip().lower(),)).fetchone()
        return dict(row) if row else None


def create_user(email: str, password: str, role: str = "viewer"):
    """The new user, or None when the email is already used."""
    hashed, salt = hash_password(password)
    user = {"user_id": secrets.token_hex(16), "email": email.strip().lower(), "role": role}
    with closing(db.connect()) as conn:
        try:
            conn.execute("INSERT INTO tbl_user (user_id, email, password_hash, role) VALUES (?, ?, ?, ?)",
                         (user["user_id"], user["email"], "%s$%s" % (salt, hashed), role))
            conn.commit()
        except db.sqlite3.IntegrityError:
            return None
    return user


def password_matches(stored: str, password: str) -> bool:
    salt, sep, hashed = (stored or "").partition("$")
    return bool(sep) and verify_password(hashed, password, salt)


@route("POST", "/api/v1/auth/signup")
def signup(handler, params):
    body = params.get("body") or {}
    missing = require(body, "email", "password")
    if missing:
        return missing
    email, password = str(body["email"]), str(body["password"])
    if not EMAIL_RE.match(email.strip()):
        return problem(422, "Invalid email", "use an address like name@example.com")
    if len(password) < MIN_PASSWORD:
        return problem(422, "Password too short", "use at least %d characters" % MIN_PASSWORD)
    user = create_user(email, password)
    if not user:
        return problem(409, "Email already exists")
    return 201, {"token": create_session(user["user_id"]), "user": user}


@route("POST", "/api/v1/auth/login")
def login(handler, params):
    body = params.get("body") or {}
    missing = require(body, "email", "password")
    if missing:
        return missing
    user = get_user_by_email(str(body["email"]))
    # Unknown email and wrong password get the same answer (no account probing).
    if not user or not password_matches(user["password_hash"], str(body["password"])):
        return problem(*INVALID)
    return 200, {"token": create_session(user["user
```
## src/static/login.html
```
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Log in · cricket score app</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="stylesheet" href="/styles.css">
</head>
<body>
  <header class="topbar"><a class="brand" href="/">cricket score app</a></header>
  <main>
    <h1>Sign In</h1>
    <form id="loginForm">
      <label>Email: <input type="email" name="email" required></label>
      <label>Password: <input type="password" name="password" required></label>
      <button type="submit">Log In</button>
    </form>
    <p>Don't have an account? <a href="#" id="switchToSignup">Sign Up</a></p>
    <form id="signupForm" style="display:none;">
      <label>Email: <input type="email" name="email" required></label>
      <label>Password: <input type="password" name="password" required></label>
      <button type="submit">Sign Up</button>
    </form>
    <p>Already have an account? <a href="#" id="switchToLogin" style="display:none;">Log In</a></p>
    <div id="message"></div>
  </main>
  <script>
    const loginForm = document.getElementById('loginForm');
    const signupForm = document.getElementById('signupForm');
    const switchToSignup = document.getElementById('switchToSignup');
    const switchToLogin = document.getElementById('switchToLogin');
    const messageDiv = document.getElementById('message');

    switchToSignup.addEventListener('click', (e) => {
      e.preventDefault();
      loginForm.style.display = 'none';
      switchToSignup.style.display = 'none';
      signupForm.style.display = 'block';
      switchToLogin.style.display = 'inline';
    });

    switchToLogin.addEventListener('click', (e) => {
      e.preventDefault();
      signupForm.style.display = 'none';
      switchToLogin.style.display = 'none';
      loginForm.style.display = 'block';
      switchToSignup.style.display = 'inline';
    });

    async function submitForm(url, formData) {
      const res = await fetch(url, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(formData)
      });
      const data = await res.json();
      if (res.ok) {
        localStorage.setItem('app.token', data.token);
        let next = '/';
        try {  // only pages of this site
          const to = new URL(new URLSearchParams(window.location.search).get('next') || '/', window.location.origin);
          if (to.origin === window.location.origin) next = to.href;
        } catch (e) { /* not an address: go home */ }
        window.location.href = next;
      } else {
        messageDiv.textContent = data.title || 'Error';
      }
    }

    loginForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const formData = new FormData(e.target);
      submitForm('/api/v1/auth/login', Object.fromEntries(formData));
    });

    signupForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const formData = new FormData(e.target);
      su
```
