# In-app notifications (notifications)

Create one anywhere with `from src.routes.notifications import notify; notify(user_id, "Title", "Body", "/link")`.
Endpoints: `GET /api/v1/notifications?unread=1&limit=&offset=` -> {data, unread}, `POST /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/read-all`. A user only ever sees their own.
