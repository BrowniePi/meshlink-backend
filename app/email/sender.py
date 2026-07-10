"""Outbound transactional email (verification + password reset).

The backend only ever sends two kinds of email, so the interface is two
methods. `get_sender()` picks a backend from settings: "console" (dev — logs
the full link so you can click it out of the uvicorn output), "resend", or
"brevo".
"""
from typing import Protocol

from ..config import get_settings


class EmailSender(Protocol):
    def send_verification_email(self, to: str, link: str) -> None: ...
    def send_reset_email(self, to: str, link: str) -> None: ...


def get_sender() -> EmailSender:
    backend = get_settings().email_backend
    if backend == "resend":
        from .resend_backend import ResendEmailSender
        return ResendEmailSender()
    if backend == "brevo":
        from .brevo_backend import BrevoEmailSender
        return BrevoEmailSender()
    from .console_backend import ConsoleEmailSender
    return ConsoleEmailSender()
