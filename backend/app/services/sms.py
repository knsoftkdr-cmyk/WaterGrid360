"""Text messages to citizens (one-time codes and complaint updates). Providers: twilio, or log for development.

The "log" provider writes the message to the server log, so it is refused when APP_ENV=production. Nothing here ever
returns a code to the caller; a code only leaves the server through the SMS provider.
"""
import logging

import httpx

from ..config import get_settings

log = logging.getLogger("watergrid.sms")


class SmsNotConfigured(RuntimeError):
    pass


def configured() -> bool:
    s = get_settings()
    if s.sms_provider == "twilio":
        return bool(s.twilio_account_sid and s.twilio_auth_token and s.twilio_from)
    return s.sms_provider == "log" and s.app_env.lower() != "production"


def mask(mobile: str) -> str:
    return f"{mobile[:3]} {'•' * 6}{mobile[-4:]}" if len(mobile) >= 8 else "••••"


def send(mobile: str, text: str) -> None:
    s = get_settings()
    if not configured():
        raise SmsNotConfigured("SMS is not set up")
    if s.sms_provider == "log":
        log.warning("SMS to %s: %s", mask(mobile), text)
        return
    r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Messages.json",
                   auth=(s.twilio_account_sid, s.twilio_auth_token),
                   data={"To": mobile, "From": s.twilio_from, "Body": text}, timeout=10)
    r.raise_for_status()
