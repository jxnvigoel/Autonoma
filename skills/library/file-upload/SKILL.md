# File upload (file-upload)

Send the file bytes as the request body: `fetch("/api/v1/files?name=" + encodeURIComponent(file.name), {method: "POST", headers: {"Content-Type": file.type, Authorization}, body: file})` -> 201 {id, name, size, contentType}. Allowed types and size are at the top of `src/routes/files.py`.
