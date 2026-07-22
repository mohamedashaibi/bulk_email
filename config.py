import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # RabbitMQ topology
    RABBITMQ_URL: str = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    MAIN_EXCHANGE: str = "email_blast_ex"
    DEAD_EXCHANGE: str = "email_blast_dlx"
    MAIN_QUEUE: str = "email_blast"
    RETRY_QUEUE: str = "email_blast_retry"
    DEAD_QUEUE: str = "email_blast_dead"

    # SMTP / email
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SENDER_NAME: str = os.getenv("SENDER_NAME", "Your Brand")
    EMAIL_SUBJECT: str = os.getenv("EMAIL_SUBJECT", "An Exclusive Offer Just for You")

    # Retry strategy
    MAX_RETRIES: int = 3
    # Exponential back-off per attempt (milliseconds): 1 min → 5 min → 15 min
    RETRY_DELAYS_MS: list[int] = [60_000, 300_000, 900_000]

    # Throughput tuning
    CONSUMER_PREFETCH: int = 50    # messages in-flight per worker
    PRODUCER_BATCH: int = 500      # rows published per RabbitMQ confirm-batch

    # Excel / SQLite
    EXCEL_PATH: str = os.getenv("EXCEL_PATH", "customers.xlsx")
    EMAIL_COL: str = os.getenv("EMAIL_COL", "email")
    NAME_COL: str = os.getenv("NAME_COL", "name")
    STATUS_DB: str = os.getenv("STATUS_DB", "email_status.db")
