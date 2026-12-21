#!/bin/sh
# Single-container mode for hosts without separate background workers or
# pre-deploy hooks (e.g. Render's free plan). Used by render.yaml.
# The paid setup (render.production.yaml) runs these as separate services instead.
#
# 1. migrations (guarded by a Postgres advisory lock in alembic/env.py, so
#    concurrent starts can't race) and the idempotent demo seed,
# 2. the notification worker and the People worker, each restarted if it exits,
# 3. the API. If the API exits, the container exits and the platform restarts it.
#
# SIGTERM is forwarded to every process, so workers finish their current job.
set -e

echo "start-all: applying migrations"
alembic upgrade head
python -m app.seed

# Run a command forever. `|| status=$?` matters: under `set -e` a plain failing
# command would end this loop the first time a worker crashed.
supervise() {
  name=$1
  shift
  stopping=0
  child=
  trap 'stopping=1; [ -z "$child" ] || kill -TERM "$child" 2>/dev/null || true' TERM
  while [ "$stopping" -eq 0 ]; do
    status=0
    "$@" &
    child=$!
    wait "$child" || status=$?
    # A signal interrupts `wait`; wait again until the child has really finished.
    while kill -0 "$child" 2>/dev/null; do wait "$child" || true; done
    [ "$stopping" -eq 0 ] || break
    echo "start-all: $name exited with status $status, restarting in 5s" >&2
    sleep 5 &
    child=$!
    wait "$child" || true
  done
}

supervise "notification worker" python -m app.worker &
pids=$!

if [ -n "${PEOPLE_API_URL:-}" ]; then
  supervise "People worker" python -m app.people_worker &
  pids="$pids $!"
else
  echo "start-all: ERROR: PEOPLE_API_URL is not set, so the People worker is NOT running." \
    "Approved vacations are queued in people_deductions and not deducted until it is configured." >&2
fi

echo "start-all: starting API on port ${PORT:-8000}"
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --timeout-graceful-shutdown 20 &
api=$!

trap 'kill -TERM $api $pids 2>/dev/null || true' TERM INT
status=0
wait "$api" || status=$?
while kill -0 "$api" 2>/dev/null; do
  status=0
  wait "$api" || status=$?
done
kill -TERM $pids 2>/dev/null || true
wait || true
echo "start-all: API exited with status $status" >&2
exit "$status"
