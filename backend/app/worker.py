"""Notification worker: consumes `request.decided` events from RabbitMQ.

Run: python -m app.worker

For each event it (1) stores an in-app notification for the employee and
(2) "sends" an email (logged; a real system would call an email provider here).

Reliability choices:
- Manual acks: a message is removed from the queue only AFTER we processed it.
  If the worker crashes mid-way, RabbitMQ redelivers it to the next consumer.
- At-least-once delivery means duplicates are possible, so processing must be
  idempotent: notifications.vacation_request_id is UNIQUE and we insert with
  ON CONFLICT DO NOTHING, so a redelivered message is harmless.
- prefetch_count limits how many unacked messages this worker holds at once.
- Malformed messages are rejected without requeue (otherwise they'd loop
  forever: a "poison message"). Production would route them to a dead-letter queue.
"""

import json
import logging
import signal
import time
from datetime import date
from typing import Any

import pika
from pika.adapters.blocking_connection import BlockingChannel
from pika.spec import Basic, BasicProperties
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.messaging import REQUEST_DECIDED_QUEUE
from app.models import Notification, User

log = logging.getLogger("worker")


def _fmt(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"  # "Feb 9, 2027"


def build_message(event: dict[str, Any]) -> str:
    status = event["status"]
    who = f" by {event['decided_by']}" if event.get("decided_by") else ""
    start, end = _fmt(event["start_date"]), _fmt(event["end_date"])
    dates = start if start == end else f"{start} to {end}"
    return f"Your vacation request for {dates} was {status}{who}."


def handle_request_decided(db: Session, event: dict[str, Any]) -> bool:
    """Store the notification + send the (fake) email. Returns False if it was a duplicate."""
    message = build_message(event)
    inserted_id = db.execute(
        pg_insert(Notification)
        .values(user_id=event["employee_id"], vacation_request_id=event["request_id"], message=message)
        .on_conflict_do_nothing(index_elements=["vacation_request_id"])
        .returning(Notification.id)
    ).scalar_one_or_none()
    db.commit()

    if inserted_id is None:
        log.info("Duplicate event for request %s ignored", event["request_id"])
        return False

    employee = db.get(User, event["employee_id"])
    email = employee.email if employee else "<deleted user>"
    log.info("[fake email] to=%s subject='Vacation request %s' body=%r", email, event["status"], message)
    return True


def _on_message(channel: BlockingChannel, method: Basic.Deliver, _: BasicProperties, body: bytes) -> None:
    try:
        event = json.loads(body)
        if not isinstance(event, dict):
            raise ValueError("message is not a JSON object")
        if event.get("type") != "request.decided":
            raise ValueError(f"unexpected event type {event.get('type')!r}")
    except (json.JSONDecodeError, ValueError) as exc:
        log.error("Dropping malformed message: %s (%r)", exc, body[:200])
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return

    try:
        with SessionLocal() as db:
            handle_request_decided(db, event)
        channel.basic_ack(delivery_tag=method.delivery_tag)
    except Exception:
        # Probably transient (e.g. DB restarting): put it back and slow down a bit.
        log.exception("Failed to process request %s, requeueing", event.get("request_id"))
        time.sleep(2)
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)


class _Shutdown(Exception):
    """Raised from the SIGTERM handler to leave start_consuming() cleanly."""


def _raise_shutdown(signum: int, _frame: object) -> None:
    raise _Shutdown(signal.Signals(signum).name)


RECONNECT_INITIAL_DELAY = 1.0
RECONNECT_MAX_DELAY = 30.0


def run(connect=pika.BlockingConnection, sleep=time.sleep, max_iterations: int | None = None) -> None:
    """Consume forever, reconnecting with exponential backoff on any broker error.

    Platforms (Render, Fly, Docker) stop containers with SIGTERM: we stop
    consuming and close the connection; unacked messages go back to the queue.
    `connect`, `sleep` and `max_iterations` are injectable for tests.
    """
    params = pika.URLParameters(get_settings().rabbitmq_url)  # amqp:// or amqps://
    params.heartbeat = 30
    params.blocked_connection_timeout = 60
    delay = RECONNECT_INITIAL_DELAY
    iterations = 0
    while max_iterations is None or iterations < max_iterations:  # reconnect loop
        iterations += 1
        connection = None
        try:
            connection = connect(params)
            channel = connection.channel()
            channel.queue_declare(queue=REQUEST_DECIDED_QUEUE, durable=True)
            channel.basic_qos(prefetch_count=10)
            channel.basic_consume(queue=REQUEST_DECIDED_QUEUE, on_message_callback=_on_message)
            log.info("Worker listening on queue %r", REQUEST_DECIDED_QUEUE)
            delay = RECONNECT_INITIAL_DELAY  # connected: reset the backoff
            channel.start_consuming()
            log.warning("Consumer stopped unexpectedly, reconnecting")
        except (_Shutdown, KeyboardInterrupt) as exc:
            log.info("Worker stopping (%s)", exc or "interrupt")
            _close_quietly(connection)
            return
        except (pika.exceptions.AMQPError, OSError) as exc:
            # Connection refused/lost, broker restart, channel closed by broker...
            log.warning("RabbitMQ error (%s: %s), reconnecting in %.0fs", exc.__class__.__name__, exc, delay)
        except Exception:
            log.exception("Unexpected worker error, reconnecting in %.0fs", delay)
        _close_quietly(connection)
        sleep(delay)
        delay = min(delay * 2, RECONNECT_MAX_DELAY)


def _close_quietly(connection) -> None:
    try:
        if connection is not None and connection.is_open:
            connection.close()
    except Exception:  # already broken; nothing useful to do
        pass


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("pika").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, _raise_shutdown)
    log.info("Starting notification worker (environment=%s)", settings.environment)
    run()


if __name__ == "__main__":
    main()
