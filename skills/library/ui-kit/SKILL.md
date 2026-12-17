# UI kit (ui-kit)

Every page: `<link rel="stylesheet" href="/ui.css">` and `<script src="/api.js"></script>`, then
- `API.get/post/patch/del(path, body)` -> data, or throws an Error whose message is the Problem title/detail;
- `API.token` (localStorage) is sent as a bearer token; a 401 sends the person to /login.html when it exists;
- `UI.toast(msg, "ok"|"err")`, `UI.table(el, rows, [{key, label, format}])`, `UI.list(el, path, columns)` (cursor or offset paging with a "Load more" button), `UI.esc(text)`, `UI.formData(form)`.
Classes: `.app-shell .topbar .container .card .grid .stat .btn .btn-primary .btn-ghost .badge .field .table .empty .skeleton`.
Text is always set with textContent or `UI.esc` (no HTML injection).
