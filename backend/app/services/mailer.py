"""Outgoing e-mail over SMTP (works with Gmail / Google Workspace app passwords, Brevo, Office 365...).

Settings come from .env; the password never leaves the server. When SMTP is not set up, send() raises MailNotConfigured.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from ..config import get_settings

log = logging.getLogger("watergrid.mail")


class MailNotConfigured(RuntimeError):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host.strip() and s.smtp_from.strip())


def send(to: str, subject: str, text: str, html: str | None = None) -> None:
    s = get_settings()
    if not configured():
        raise MailNotConfigured("SMTP is not set up")
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    if s.smtp_port == 465:
        server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=20, context=ctx)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
        server.starttls(context=ctx)
    with server:
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(msg)
