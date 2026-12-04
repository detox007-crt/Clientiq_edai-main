"""Small SMTP sender for human-approved ClientIQ email drafts."""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from backend.utils.config import settings


class SMTPConnectionClosed(smtplib.SMTPServerDisconnected):
    """SMTP server closed the connection during a known delivery step."""

    def __init__(self, phase: str):
        self.phase = phase
        super().__init__(phase)


def send_email(recipient: str, subject: str, body: str) -> str:
    """Send one plain-text email and return its Message-ID."""
    if not settings.smtp_host or not settings.smtp_from_email:
        raise ValueError("SMTP_HOST and SMTP_FROM_EMAIL must be configured")
    if settings.smtp_use_ssl and settings.smtp_use_starttls:
        raise ValueError("Enable either SMTP SSL or STARTTLS, not both")
    if bool(settings.smtp_username) != bool(settings.smtp_password):
        raise ValueError("Configure both SMTP_USERNAME and SMTP_PASSWORD")

    message = EmailMessage()
    message["From"] = formataddr((settings.smtp_from_name, settings.smtp_from_email))
    message["To"] = recipient
    message["Subject"] = subject.replace("\r", " ").replace("\n", " ").strip()
    message["Message-ID"] = make_msgid()
    message.set_content(body)

    tls_context = ssl.create_default_context()
    timeout = settings.smtp_timeout_seconds
    phase = "while connecting to the server"
    try:
        if settings.smtp_use_ssl:
            client = smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=timeout,
                context=tls_context,
            )
        else:
            client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=timeout)

        with client:
            phase = "during the SMTP greeting"
            client.ehlo()
            if settings.smtp_use_starttls:
                phase = "during STARTTLS negotiation"
                client.starttls(context=tls_context)
                phase = "during the post-TLS SMTP greeting"
                client.ehlo()
            if settings.smtp_username:
                phase = "during authentication"
                client.login(settings.smtp_username, settings.smtp_password)
            phase = "during message delivery"
            refused = client.send_message(message, to_addrs=[recipient])
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
    except smtplib.SMTPServerDisconnected as exc:
        raise SMTPConnectionClosed(phase) from exc

    return message["Message-ID"]
