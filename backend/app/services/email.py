"""Outgoing email. Sending never fails the request that asked for it."""
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings

log = logging.getLogger("docuflow.email")


def deliver(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        smtp.send_message(message)


def send(to: str, subject: str, body: str) -> None:
    """Deliver, and log instead of raising. Run it after the response is sent."""
    try:
        deliver(to, subject, body)
    except Exception:
        # The address is logged, the message (which holds a link) is not.
        log.exception("email to %s could not be sent", to)
