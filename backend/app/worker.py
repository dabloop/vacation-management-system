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


def run() -> None:
    params = pika.URLParameters(get_settings().rabbitmq_url)
    params.heartbeat = 30
    while True:  # reconnect loop: survives broker restarts and startup ordering
        try:
            connection = pika.BlockingConnection(params)
            channel = connection.channel()
            channel.queue_declare(queue=REQUEST_DECIDED_QUEUE, durable=True)
            channel.basic_qos(prefetch_count=10)
            channel.basic_consume(queue=REQUEST_DECIDED_QUEUE, on_message_callback=_on_message)
            log.info("Worker listening on queue %r", REQUEST_DECIDED_QUEUE)
            channel.start_consuming()
        except pika.exceptions.AMQPConnectionError as exc:
            log.warning("RabbitMQ unavailable (%s), retrying in 3s", exc.__class__.__name__)
            time.sleep(3)
        except KeyboardInterrupt:
            log.info("Worker stopped")
            break


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    run()
