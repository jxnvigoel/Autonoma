# Docker (docker)

`docker compose up --build` serves the app on http://localhost:8000 with the database in the named volume `appdata`.
The image runs as a non-root user and has a HEALTHCHECK on /health. Set APP_VERSION at build time with `--build-arg`.
