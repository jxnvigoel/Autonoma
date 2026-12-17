# Favorites (favorites)

`PUT /api/v1/bookmarks` {entity, entityId} saves (twice is fine), `DELETE /api/v1/bookmarks?entity=&entityId=` removes, `GET /api/v1/bookmarks?entity=` lists mine. If the schema already has a favorites table, prefer the contract's endpoints and use this as the pattern.
