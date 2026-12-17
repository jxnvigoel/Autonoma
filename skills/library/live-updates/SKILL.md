# Live updates (live-updates)

`<script src="/live.js"></script>` then `Live.poll("/api/v1/x", (data) => render(data), { every: 5000, statusEl })`.
It returns `{ stop(), refresh() }`. Requests never overlap; a hidden tab pauses; errors back off up to 60 s;
`statusEl` shows "Updated 3 s ago" or the error.
