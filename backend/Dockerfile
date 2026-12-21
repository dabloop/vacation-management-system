# One image, several roles (chosen by the command): migrate, api, worker, people_worker
# and, for local development only, people_mock.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first: this layer is cached until requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Don't run as root inside the container. /data holds the local People mock's SQLite file.
RUN useradd --create-home appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data
USER appuser

EXPOSE 8000
# Default role: the API. Hosting platforms inject $PORT; locally it's 8000.
# --proxy-headers + FORWARDED_ALLOW_IPS: trust X-Forwarded-* from the platform's
# load balancer (correct client IPs/scheme in logs). WEB_CONCURRENCY = number of
# uvicorn worker processes (uvicorn reads it itself; default 1).
# `exec` makes uvicorn PID 1 so it receives SIGTERM and shuts down gracefully.
ENV FORWARDED_ALLOW_IPS="*"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --timeout-graceful-shutdown 20"]
