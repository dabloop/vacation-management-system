"""Publishing domain events to RabbitMQ.

RabbitMQ basics:
- Producer publishes a message to an *exchange*; the exchange routes it to
  *queues*; consumers read from queues and *ack* each message when done.
- We use the default exchange (""), which routes directly to the queue whose
  name equals the routing key. Simple, and enough for one consumer.
- durable queue + delivery_mode=2 (persistent) = messages survive a broker
  restart. If the worker is down, messages wait in the queue until it's back.
"""

import json
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

import pika

from app.config import get_settings
from app.models import VacationRequest

log = logging.getLogger(__name__)

REQUEST_DECIDED_QUEUE = "vacation.request_decided"


class EventPublisher(Protocol):
    def publish(self, queue: str, event: dict[str, Any]) -> None: ...


class RabbitPublisher:
    """Opens a short-lived connection per publish.

    Simple and robust for low volume (a connection per approve click). At high
    volume you'd keep a long-lived connection/channel per process instead.
    """

    def __init__(self, url: str):
        # amqp:// and amqps:// (TLS, used by hosted brokers) both work here.
        self._params = pika.URLParameters(url)
        self._params.socket_timeout = 5
        self._params.blocked_connection_timeout = 10  # broker under memory/disk alarm
        self._params.connection_attempts = 1  # retries are done by publish_safely

    def publish(self, queue: str, event: dict[str, Any]) -> None:
        with pika.BlockingConnection(self._params) as connection:
            channel = connection.channel()
            channel.queue_declare(queue=queue, durable=True)  # idempotent
            channel.basic_publish(
                exchange="",
                routing_key=queue,
                body=json.dumps(event).encode(),
                properties=pika.BasicProperties(
                    content_type="application/json",
                    delivery_mode=pika.DeliveryMode.Persistent,
                ),
            )


def get_publisher() -> EventPublisher:
    """FastAPI dependency; tests override it with an in-memory fake."""
    return RabbitPublisher(get_settings().rabbitmq_url)


def request_decided_event(req: VacationRequest) -> dict[str, Any]:
    return {
        "type": "request.decided",
        "request_id": req.id,
        "employee_id": req.employee_id,
        "status": req.status.value,
        "start_date": req.start_date.isoformat(),
        "end_date": req.end_date.isoformat(),
        "decided_by": req.decided_by_name,
    }


PUBLISH_RETRY_DELAYS = (0.5, 2.0, 5.0)  # seconds between attempts (4 attempts in total)


def publish_safely(
    publisher: EventPublisher,
    queue: str,
    event: dict[str, Any],
    *,
    retry_delays: tuple[float, ...] = PUBLISH_RETRY_DELAYS,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Runs as a background task AFTER the response was sent. Returns True if published.

    The decision is already committed in Postgres. If RabbitMQ is unreachable
    we retry a few times with backoff (covers broker restarts, network blips
    and hosted-broker failovers). If it's still down we log loudly but don't
    fail: the source of truth (the DB) is correct, only the notification is
    lost. This is the "dual write" problem; the robust fix is the
    Transactional Outbox pattern (write the event to an `outbox` table in the
    same DB transaction, and a relay publishes it later, with retries).
    """
    rid = event.get("request_id")
    for attempt, delay in enumerate((*retry_delays, None), start=1):
        try:
            publisher.publish(queue, event)
            log.info("Published %s for request %s (attempt %d)", event.get("type"), rid, attempt)
            return True
        except Exception as exc:
            if delay is None:
                log.exception(
                    "NOTIFICATION LOST: failed to publish %s for request %s after %d attempts",
                    event.get("type"), rid, attempt,
                )
                return False
            log.warning(
                "Publish of %s for request %s failed (attempt %d: %s), retrying in %.1fs",
                event.get("type"), rid, attempt, exc.__class__.__name__, delay,
            )
            sleep(delay)
    return False  # unreachable; keeps type checkers happy
