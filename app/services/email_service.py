"""Outgoing email: verification, password reset and team invites.

``EMAIL_BACKEND=smtp`` sends through any SMTP provider (SES, Postmark,
SendGrid, Mailgun, Google Workspace...). ``console`` logs the email instead,
for local development only; the app warns about it at startup and in the
setup status so it is never mistaken for working delivery.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid

from app.core.config import settings

logger = logging.getLogger("auto_reporter.email")


class EmailError(Exception):
    pass


@dataclass
class Email:
    to: str
    subject: str
    text: str


# Kept for tests and local development: the last emails "sent" by the console backend.
outbox: list[Email] = []


def delivery_configured() -> bool:
    return settings.EMAIL_BACKEND == "smtp" and bool(settings.SMTP_HOST)


def send(email: Email) -> None:
    backend = (settings.EMAIL_BACKEND or "console").lower()
    if backend == "console":
        outbox.append(email)
        del outbox[:-50]
        logger.warning("EMAIL_BACKEND=console: email to %s not delivered.\nSubject: %s\n\n%s", email.to, email.subject, email.text)
        return
    if backend != "smtp":
        raise EmailError(f"Unknown EMAIL_BACKEND '{backend}'")
    if not settings.SMTP_HOST:
        raise EmailError("SMTP_HOST is not set")

    message = EmailMessage()
    message["From"] = settings.EMAIL_FROM
    message["To"] = email.to
    message["Subject"] = email.subject
    message["Message-ID"] = make_msgid()
    message.set_content(email.text)

    security = (settings.SMTP_SECURITY or "starttls").lower()
    context = ssl.create_default_context()
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=context, timeout=20)
        else:
            server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20)
        with server:
            if security == "starttls":
                server.starttls(context=context)
            if settings.SMTP_USERNAME:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        logger.error("Email to %s failed: %s", email.to, exc)
        raise EmailError("We couldn't send the email. Try again in a few minutes.") from exc


def link(fragment: str) -> str:
    return f"{settings.APP_BASE_URL.rstrip('/')}/ui/#{fragment}"


def verification_email(to: str, name: str, token: str) -> Email:
    return Email(
        to=to,
        subject="Confirm your email for Auto-Reporter",
        text=(
            f"Hi {name},\n\nConfirm your email address to finish setting up Auto-Reporter:\n\n"
            f"{link('/verify?token=' + token)}\n\n"
            f"This link expires in {settings.VERIFY_TOKEN_TTL_HOURS} hours. "
            "If you didn't create an account, you can ignore this email.\n"
        ),
    )


def reset_email(to: str, name: str, token: str) -> Email:
    return Email(
        to=to,
        subject="Reset your Auto-Reporter password",
        text=(
            f"Hi {name},\n\nSomeone asked to reset the password for this account. To choose a new password, open:\n\n"
            f"{link('/reset?token=' + token)}\n\n"
            f"This link expires in {settings.RESET_TOKEN_TTL_MINUTES} minutes and works once. "
            "If it wasn't you, ignore this email; your password stays the same.\n"
        ),
    )


def invite_email(to: str, inviter: str, organization: str, token: str) -> Email:
    return Email(
        to=to,
        subject=f"{inviter} invited you to {organization} on Auto-Reporter",
        text=(
            f"{inviter} invited you to join {organization} on Auto-Reporter, "
            "which turns Slack conversations into status reports.\n\n"
            f"Accept the invitation:\n\n{link('/invite?token=' + token)}\n\n"
            f"This invitation expires in {settings.INVITE_TTL_DAYS} days.\n"
        ),
    )
