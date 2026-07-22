"""
SMTP email sender with persistent per-thread connection pooling.
Each consumer worker keeps one open SMTP session and re-connects on failure.
"""

import smtplib
import ssl
import threading
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from config import Config

cfg = Config()
_local = threading.local()

# ── Email template ─────────────────────────────────────────────────────────────
HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>{subject}</title>
  <style>
    body {{ margin:0; padding:0; background:#f5f5f5; font-family:'Helvetica Neue',Helvetica,Arial,sans-serif; }}
    .wrapper {{ max-width:600px; margin:40px auto; background:#fff; border-radius:8px; overflow:hidden; }}
    .header {{ background:#0f0f0f; padding:32px 40px; }}
    .header h1 {{ margin:0; color:#fff; font-size:26px; font-weight:700; letter-spacing:-0.5px; line-height:1.3; }}
    .body {{ padding:36px 40px; }}
    .body p {{ color:#444; font-size:15px; line-height:1.7; margin:0 0 16px; }}
    .cta {{ display:inline-block; margin-top:8px; padding:14px 32px; background:#0f0f0f;
            color:#fff; text-decoration:none; border-radius:6px; font-size:15px; font-weight:600;
            letter-spacing:0.2px; }}
    .footer {{ padding:20px 40px; border-top:1px solid #eee; }}
    .footer p {{ margin:0; font-size:12px; color:#999; line-height:1.6; }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="header">
      <h1>Hi {name}, this one's for you.</h1>
    </div>
    <div class="body">
      <p>
        We've put together an exclusive offer tailored just for you. Whether you're looking
        for something new or coming back to an old favourite, now is the perfect time.
      </p>
      <p>
        Use your personal discount at checkout — no code needed. This offer is tied to
        your account and expires in <strong>48 hours</strong>.
      </p>
      <a href="#" class="cta">Claim Your Offer</a>
    </div>
    <div class="footer">
      <p>
        You received this because you're a valued customer.<br/>
        To unsubscribe, reply with "unsubscribe" or click
        <a href="#" style="color:#999;">here</a>.
      </p>
    </div>
  </div>
</body>
</html>
"""

TEXT_TEMPLATE = """\
Hi {name},

We have an exclusive offer ready for you — no code needed, just log in and
shop within the next 48 hours.

Visit our site to claim it: [link]

To unsubscribe, reply "unsubscribe" to this email.
"""


def _get_smtp() -> smtplib.SMTP:
    """Return a cached per-thread SMTP connection, reconnecting if stale."""
    smtp: smtplib.SMTP | None = getattr(_local, "smtp", None)
    if smtp is not None:
        try:
            smtp.noop()
            return smtp
        except Exception:
            pass  # connection dropped — reconnect below

    context = ssl.create_default_context()
    smtp = smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=30)
    smtp.ehlo()
    smtp.starttls(context=context)
    smtp.login(cfg.SMTP_USER, cfg.SMTP_PASSWORD)
    _local.smtp = smtp
    return smtp


def send_email(to_email: str, to_name: str) -> None:
    """
    Send a personalised promotional email.
    Raises on any SMTP error — callers handle retry logic.
    """
    msg = MIMEMultipart("alternative")
    msg["Subject"] = cfg.EMAIL_SUBJECT
    msg["From"] = f"{cfg.SENDER_NAME} <{cfg.SMTP_USER}>"
    msg["To"] = to_email

    msg.attach(MIMEText(TEXT_TEMPLATE.format(name=to_name), "plain"))
    msg.attach(MIMEText(HTML_TEMPLATE.format(name=to_name, subject=cfg.EMAIL_SUBJECT), "html"))

    smtp = _get_smtp()
    smtp.sendmail(cfg.SMTP_USER, [to_email], msg.as_string())


def close_smtp() -> None:
    """Gracefully close the thread-local SMTP connection."""
    smtp: smtplib.SMTP | None = getattr(_local, "smtp", None)
    if smtp:
        try:
            smtp.quit()
        except Exception:
            pass
        _local.smtp = None
