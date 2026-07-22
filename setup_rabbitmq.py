"""
Idempotent RabbitMQ topology setup.
Run once before starting producer/consumers.

Topology:
  main exchange  ──▶  main queue   ──▶ consumer sends email
                                         │
                                         │ fail (retry < MAX)
                                         ▼
                       retry queue  (per-attempt TTL)
                                         │ TTL expires
                                         ▼
                       DLX ──▶ main queue  (re-delivered)
                                         │
                                         │ fail (retry >= MAX)
                                         ▼
                       dead queue   (inspect / re-drive manually)
"""

import pika
from config import Config

cfg = Config()


def setup() -> None:
    params = pika.URLParameters(cfg.RABBITMQ_URL)
    conn = pika.BlockingConnection(params)
    ch = conn.channel()

    # ── Dead-letter exchange (fanout into dead queue) ─────────────────────────
    ch.exchange_declare(cfg.DEAD_EXCHANGE, exchange_type="fanout", durable=True)
    ch.queue_declare(cfg.DEAD_QUEUE, durable=True)
    ch.queue_bind(cfg.DEAD_QUEUE, cfg.DEAD_EXCHANGE)

    # ── Main exchange & queue ─────────────────────────────────────────────────
    ch.exchange_declare(cfg.MAIN_EXCHANGE, exchange_type="direct", durable=True)
    ch.queue_declare(
        cfg.MAIN_QUEUE,
        durable=True,
        arguments={
            # messages that expire from the retry queue come back here
        },
    )
    ch.queue_bind(cfg.MAIN_QUEUE, cfg.MAIN_EXCHANGE, routing_key=cfg.MAIN_QUEUE)

    # ── Retry queue (no consumers; TTL → DLX → main queue) ───────────────────
    # We use per-message `expiration` so each retry attempt uses a different
    # delay.  The queue-level DLX routes expired messages back to main exchange.
    ch.queue_declare(
        cfg.RETRY_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": cfg.MAIN_EXCHANGE,
            "x-dead-letter-routing-key": cfg.MAIN_QUEUE,
        },
    )

    conn.close()
    print("RabbitMQ topology ready.")


if __name__ == "__main__":
    setup()
