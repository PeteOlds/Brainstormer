"""Minimal email delivery: SMTP when configured, console log otherwise."""

import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

from flask import current_app

logger = logging.getLogger(__name__)


def _config(key: str, default: Optional[str] = None) -> Optional[str]:
    try:
        return current_app.config.get(key, default)
    except RuntimeError:
        import os

        return os.getenv(key, default)


# Shared outbound email templates. Keys are the send-side names — flow names
# (e.g. "password_reset") or notification event types (e.g. "new_idea"). Extra
# keys (e.g. "invite") arrive with their flows. Placeholders ({link},
# {entity_id}, ...) are filled per send.
EMAIL_TEMPLATES: dict[str, dict[str, str]] = {
    # REQ.071 — password reset delivery.
    "password_reset": {
        "subject": "Reset your Brainstormer password",
        "text_body": (
            "You requested a password reset.\n\n"
            "{link}\n\n"
            "This link expires in 1 hour. If you did not request this, "
            "ignore this email."
        ),
        "html_body": (
            "<p>You requested a password reset.</p>"
            '<p><a href="{link}">Reset your password</a></p>'
            "<p>This link expires in 1 hour. If you did not request this, "
            "ignore this email.</p>"
        ),
    },
    # REQ.070 — notification fan-out emails, keyed by event type.
    "new_idea": {
        "subject": "New idea",
        "text_body": "{event_label} — {entity_type} {entity_id}: {payload}",
    },
    "idea_update": {
        "subject": "Idea update",
        "text_body": "{event_label} — {entity_type} {entity_id}: {payload}",
    },
    "new_comment": {
        "subject": "New comment",
        "text_body": "{event_label} — {entity_type} {entity_id}: {payload}",
    },
    "new_release": {
        "subject": "New release",
        "text_body": "{event_label} — {entity_type} {entity_id}: {payload}",
    },
    "new_analysis": {
        "subject": "New analysis ready",
        "text_body": "{event_label} — {entity_type} {entity_id}: {payload}",
    },
    "verification_failed": {
        "subject": "Verification failed",
        "text_body": "{event_label} — {entity_type} {entity_id}: {payload}",
    },
    # REQ.072 — instance invite.
    "invite": {
        "subject": "You have been invited to Brainstormer",
        "text_body": (
            "You have been invited to join {instance_name} on Brainstormer.\n\n"
            "{link}\n\n"
            "This invite expires in {expires_hours} hours. If you did not expect this, "
            "ignore this email."
        ),
        "html_body": (
            "<p>You have been invited to join <strong>{instance_name}</strong> on Brainstormer.</p>"
            '<p><a href="{link}">Accept invite</a></p>'
            "<p>This invite expires in {expires_hours} hours. If you did not expect this, "
            "ignore this email.</p>"
        ),
    },
}

DEFAULT_EMAIL_TEMPLATE = "password_reset"


def get_email_template(name: str = DEFAULT_EMAIL_TEMPLATE) -> dict[str, str]:
    """Return the outbound email template by name, with a generic default."""
    template = EMAIL_TEMPLATES.get(name)
    if template is None:
        template = {
            "subject": "Brainstormer",
            "text_body": "You have a new Brainstormer notification.",
        }
    return {
        "subject": str(template.get("subject") or ""),
        "text_body": str(template.get("text_body") or ""),
        "html_body": str(template.get("html_body") or ""),
    }


def render_email(
    name: str = DEFAULT_EMAIL_TEMPLATE, **context: str
) -> tuple[str, str, Optional[str]]:
    """Fill an email template and return (subject, text_body, html_body)."""
    template = get_email_template(name)
    text_body = template["text_body"].format(**context)
    html_body = template.get("html_body") or None
    if html_body:
        html_body = html_body.format(**context)
    subject = template["subject"].format(**context)
    return subject, text_body, html_body


def send_email_template(
    name: str = DEFAULT_EMAIL_TEMPLATE, *, to: str, **context: str
) -> None:
    """Send an email from the shared template registry (SMTP or console in dev)."""
    subject, text_body, html_body = render_email(name, **context)
    send_email(to=to, subject=subject, text_body=text_body, html_body=html_body)


def send_email(
    to: str, subject: str, text_body: str, html_body: Optional[str] = None
) -> None:
    """Send an email, or log it to the console in dev mode."""
    host = _config("SMTP_HOST")
    sender = (
        _config("SMTP_FROM") or _config("SMTP_USER") or "noreply@brainstormer.local"
    )

    if not host:
        # Dev mode: no SMTP configured. Log the message so the reset link
        # is still reachable during local development and tests.
        logger.warning("EMAIL (dev, no SMTP_HOST): to=%s subject=%s", to, subject)
        logger.warning("EMAIL BODY:\n%s", text_body)
        return

    port = int(_config("SMTP_PORT", "587") or 587)
    user = _config("SMTP_USER")
    password = _config("SMTP_PASSWORD")
    use_tls = (_config("SMTP_USE_TLS", "true") or "true").lower() in (
        "1",
        "true",
        "yes",
    )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(host, port, timeout=15) as smtp:
        if use_tls:
            smtp.starttls()
        if user and password:
            smtp.login(user, password)
        smtp.send_message(msg)
