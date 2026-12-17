# Health and readiness (health-check)

The contract's health path answers 200 {status: "ok", modules: {httpServer, sqlite3}, database, version, uptimeSeconds};
the readiness path answers 503 with a Problem body when the database cannot be reached. No authentication.
