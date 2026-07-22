# Assumptions & Design Decisions

## Original Prompt

> "I have a list of 1 million customer emails with their names in an Excel file and I want
> to send a promotional email to all of them. I need it to run asynchronously and max retries
> should be 3. Should be personalized based on customer name. If errors occur or sending fails,
> add a column to the Excel file and mark as failed. If success, mark as successful. Let's say
> we are using RabbitMQ as a message broker. I need this to be efficient."

---

## Assumptions

### Input File
- The Excel file has a header row with at least two named columns: one for email addresses and
  one for customer names. Default column names are `email` and `name` (case-insensitive).
  These are configurable via `.env` (`EMAIL_COL`, `NAME_COL`).
- Rows with a missing or malformed email address (no `@`) are silently skipped and counted
  as invalid — they are not published to RabbitMQ and are not written to the status DB.
- The active worksheet (first sheet) is used. Multi-sheet workbooks are not handled.

### "Max retries should be 3"
- Interpreted as: 1 original attempt + 3 retries = 4 total delivery attempts before a
  message is permanently marked FAILED.
- Retry back-off is exponential: 1 min → 5 min → 15 min between attempts.
- Back-off is implemented via per-message TTL on a dead-letter retry queue — no RabbitMQ
  plugins (e.g. `x-delayed-message`) are required.

### Email Sending
- SMTP with STARTTLS is used (e.g. Gmail, SendGrid SMTP relay, AWS SES SMTP).
  A raw HTTP API (SendGrid REST, Mailgun API) was not chosen because SMTP is provider-agnostic.
- Each consumer worker keeps one persistent SMTP connection per thread and reconnects
  automatically if the session goes stale.
- The promotional email template is baked in (`email_sender.py`). Copy and subject line
  are configurable via `.env`. The HTML template is intentionally minimal and readable.

### "Add a column to the Excel file"
- Directly patching a 1M-row `.xlsx` in-place is slow (~2–3 minutes) because openpyxl
  must load the entire workbook into memory to write it back.
- The default finalize mode outputs a `customers_result.csv` (instantaneous) with columns:
  `row_index, email, name, status, attempts, error`.
- The original `.xlsx` can still be patched by running `python finalize.py --excel`, which
  writes a new file `customers_result.xlsx` (does not overwrite the source).

### Concurrency Model
- The producer is single-process. A single Python process can publish ~10 000–50 000
  messages/second to RabbitMQ, which is fast enough to outpace even 20 SMTP workers.
- Consumers are run as separate OS processes (`multiprocessing`) to bypass the Python GIL.
  A single invocation `python consumer.py 8` spawns 8 workers.
- Status writes from multiple consumer processes share one SQLite file. SQLite WAL mode
  (Write-Ahead Logging) with `PRAGMA synchronous=NORMAL` handles concurrent writers without
  a separate status service.

### RabbitMQ
- A local or self-hosted RabbitMQ instance is assumed. Cloud brokers (CloudAMQP, AWS MQ)
  work without code changes — only `RABBITMQ_URL` in `.env` needs updating.
- All queues and exchanges are declared `durable=True` and messages are published as
  `Persistent` so the queue survives a broker restart mid-run.
- The retry queue has no consumers — it exists only to hold messages until their TTL
  expires and they dead-letter back to the main queue.

### What Is Not Handled
- **Unsubscribe / suppression list**: No suppression check is performed before sending.
  Integrate your own list by filtering rows in `producer.py` before calling `upsert_pending`.
- **Rate limiting by the SMTP provider**: If your provider enforces a sending rate cap
  (e.g. 100/second), reduce `CONSUMER_PREFETCH` and/or run fewer worker processes.
- **Duplicate sends on crash**: If a consumer crashes mid-acknowledgement, RabbitMQ
  re-delivers the message. The consumer does not check the status DB before sending, so a
  crash between `send_email()` succeeding and `basic_ack()` being sent will cause one
  duplicate send per affected message. For a promotional blast this is acceptable; for
  transactional email add an idempotency check against the DB.
- **HTML rendering across clients**: The email template was tested for structural correctness
  only. Full rendering QA across Outlook, Gmail, and Apple Mail is out of scope.
