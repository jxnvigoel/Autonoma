# Audit log (audit-log)

Call `from src.routes.audit import record; record(user_id, "update", "tbl_match", match_id, {"status": "live"})` after every change that matters. Admins read it at `GET /api/v1/audit?entity=&actor=`.
