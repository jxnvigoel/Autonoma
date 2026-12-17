# CI pipeline (ci-pipeline)

`.github/workflows/ci.yml` runs the same commands as the engine's CI (compile, unittest) on Python 3.9 and 3.12, then builds the Docker image when a Dockerfile exists.
