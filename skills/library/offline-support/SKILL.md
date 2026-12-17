# Offline support (offline-support)

Add `<script src="/offline.js"></script>` to every page. It registers `/sw.js` and toggles a banner (`#offline-banner`) on `online`/`offline` events. The service worker serves the app shell from cache and answers GET /api/ requests network-first, falling back to the last cached answer (header `X-From-Cache: 1`).
