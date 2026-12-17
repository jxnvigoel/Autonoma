# Admin: users and roles (admin-users)

`GET /api/v1/admin/users?q=&limit=&offset=` and `PATCH /api/v1/admin/users/{id}` {role}, both `authorize(handler, "admin")`.
Use `authorize(handler, "admin", "editor")` the same way for other protected endpoints.
