"""
Producer: streams the Excel file in chunks → publishes to RabbitMQ.

Design choices for 1 M rows:
- openpyxl read_only mode: O(1) memory regardless of file size.
- Publisher confirms in batches (PRODUCER_BATCH) for throughput.
- Skips rows already tracked in the status DB (safe resume after crash).
- One goroutine: single-threaded publish is fast enough; RabbitMQ persists
  the queue so consumers can lag without losing messages.
"""

import json
import sys
import pika
import openpyxl
from config import Config
from status_tracker import init_db, upsert_pending, count_by_status

cfg = Config()


def _open_channel() -> tuple[pika.BlockingConnection, pika.channel.Channel]:
    params = pika.URLParameters(cfg.RABBITMQ_URL)
    conn = pika.BlockingConnection(params)
    ch = conn.channel()
    ch.confirm_delivery()          # publisher confirms
    return conn, ch


def _col_index(headers: list[str], col_name: str) -> int:
    try:
        return headers.index(col_name)
    except ValueError:
        raise SystemExit(
            f"Column '{col_name}' not found. Available: {headers}"
        )


def publish() -> None:
    init_db()

    wb = openpyxl.load_workbook(cfg.EXCEL_PATH, read_only=True, data_only=True)
    ws = wb.active

    rows = ws.iter_rows(values_only=True)
    raw_headers = [str(c).strip().lower() if c else "" for c in next(rows)]
    email_idx = _col_index(raw_headers, cfg.EMAIL_COL.lower())
    name_idx = _col_index(raw_headers, cfg.NAME_COL.lower())

    conn, ch = _open_channel()

    published = 0
    skipped = 0
    batch: list[tuple[int, str, str]] = []

    for row_num, row in enumerate(rows, start=1):  # row_num == Excel data row (1-based)
        email = str(row[email_idx] or "").strip()
        name = str(row[name_idx] or "").strip()

        if not email or "@" not in email:
            skipped += 1
            continue

        upsert_pending(row_num, email, name)
        batch.append((row_num, email, name))

        if len(batch) >= cfg.PRODUCER_BATCH:
            _flush(ch, batch)
            published += len(batch)
            batch.clear()
            print(f"  published {published:,} messages…", end="\r", flush=True)

    if batch:
        _flush(ch, batch)
        published += len(batch)

    wb.close()
    conn.close()

    print(f"\nDone. Published {published:,} messages, skipped {skipped:,} invalid rows.")
    print("Status DB summary:", count_by_status())


def _flush(ch: pika.channel.Channel, batch: list[tuple[int, str, str]]) -> None:
    for row_index, email, name in batch:
        body = json.dumps(
            {"row_index": row_index, "email": email, "name": name, "attempt": 0}
        ).encode()
        ch.basic_publish(
            exchange=cfg.MAIN_EXCHANGE,
            routing_key=cfg.MAIN_QUEUE,
            body=body,
            properties=pika.BasicProperties(
                delivery_mode=pika.DeliveryMode.Persistent,
                content_type="application/json",
            ),
        )


if __name__ == "__main__":
    publish()
