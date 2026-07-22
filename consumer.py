"""
Consumer worker — run as many parallel processes as needed.

Retry strategy (no RabbitMQ plugins required):
  attempt 0,1,2 → on failure, republish to RETRY_QUEUE with per-message TTL.
                  TTL expires → message DLXs back to MAIN_QUEUE with attempt+1.
  attempt 3     → mark FAILED in SQLite, ack (drop the message).

Run multiple workers for throughput:
  python consumer.py          # one worker
  python consumer.py 8        # eight parallel workers (via multiprocessing)
"""

import json
import logging
import multiprocessing
import signal
import sys
import pika
from config import Config
from email_sender import close_smtp, send_email
from status_tracker import init_db, mark_failed, mark_success

cfg = Config()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(process)d] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


def _process_message(
    ch: pika.channel.Channel,
    method: pika.spec.Basic.Deliver,
    _props: pika.spec.BasicProperties,
    body: bytes,
) -> None:
    try:
        msg: dict = json.loads(body)
    except json.JSONDecodeError:
        ch.basic_ack(method.delivery_tag)
        return

    row_index: int = msg["row_index"]
    email: str = msg["email"]
    name: str = msg["name"]
    attempt: int = msg.get("attempt", 0)

    try:
        send_email(email, name)
        mark_success(row_index, attempt + 1)
        ch.basic_ack(method.delivery_tag)
        log.debug("OK  %s (row %d, attempt %d)", email, row_index, attempt + 1)

    except Exception as exc:
        next_attempt = attempt + 1

        if attempt >= cfg.MAX_RETRIES:
            # attempt=3 means we've already retried 3 times → give up
            mark_failed(row_index, next_attempt, str(exc))
            ch.basic_ack(method.delivery_tag)          # drop — exhausted retries
            log.warning("FAIL %s (row %d) after %d attempts: %s", email, row_index, next_attempt, exc)
        else:
            # Schedule retry: publish to retry queue with TTL-based delay
            # attempt 0 → 1 min, attempt 1 → 5 min, attempt 2 → 15 min
            delay_ms = cfg.RETRY_DELAYS_MS[attempt]
            retry_body = json.dumps(
                {"row_index": row_index, "email": email, "name": name, "attempt": next_attempt}
            ).encode()
            ch.basic_publish(
                exchange="",
                routing_key=cfg.RETRY_QUEUE,
                body=retry_body,
                properties=pika.BasicProperties(
                    delivery_mode=pika.DeliveryMode.Persistent,
                    content_type="application/json",
                    expiration=str(delay_ms),          # per-message TTL (ms, as string)
                ),
            )
            ch.basic_ack(method.delivery_tag)
            log.info("RETRY %s (row %d) in %ds [attempt %d/%d]",
                     email, row_index, delay_ms // 1000, next_attempt, cfg.MAX_RETRIES)


def _run_worker() -> None:
    init_db()

    params = pika.URLParameters(cfg.RABBITMQ_URL)
    conn = pika.BlockingConnection(params)
    ch = conn.channel()
    ch.basic_qos(prefetch_count=cfg.CONSUMER_PREFETCH)
    ch.basic_consume(cfg.MAIN_QUEUE, on_message_callback=_process_message)

    def _shutdown(sig, _frame):
        log.info("Shutting down worker…")
        ch.stop_consuming()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    log.info("Worker started. Listening on '%s'…", cfg.MAIN_QUEUE)
    try:
        ch.start_consuming()
    finally:
        close_smtp()
        conn.close()
        log.info("Worker stopped.")


def run_workers(n: int = 1) -> None:
    if n == 1:
        _run_worker()
        return

    processes: list[multiprocessing.Process] = []
    for _ in range(n):
        p = multiprocessing.Process(target=_run_worker, daemon=True)
        p.start()
        processes.append(p)
        log.info("Spawned worker PID %d", p.pid)

    try:
        for p in processes:
            p.join()
    except KeyboardInterrupt:
        log.info("Interrupt received — stopping all workers…")
        for p in processes:
            p.terminate()
        for p in processes:
            p.join()


if __name__ == "__main__":
    n_workers = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    run_workers(n_workers)
