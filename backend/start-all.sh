#!/bin/sh
# Single-container mode for hosts without separate background workers or
# pre-deploy hooks (e.g. Render's free plan). Used by render.yaml.
# The paid setup (render.production.yaml) runs these as separate services instead.
#
# 1. migrations (guarded by a Postgres advisory lock in alembic/env.py, so
#    concurrent starts can't race) and the idempotent demo seed,
# 2. the notification worker as a separate process, restarted if it exits,
# 3. the API as the main process (receives SIGTERM from the platform).
set -e

echo "start-all: applying migrations"
alembic upgrade head
python -m app.seed

(
  while true; do
    python -m app.worker
    echo "start-all: worker exited with status $?, restarting in 5s" >&2
    sleep 5
  done
) &

echo "start-all: starting API on port ${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --timeout-graceful-shutdown 20
