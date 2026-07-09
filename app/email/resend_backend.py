"""Production email backend: sends via the Resend HTTP API.

Requires MESHLINK_RESEND_API_KEY and a verified sending domain for
MESHLINK_EMAIL_FROM (both are prod prerequisites; dev uses the console
backend). Raises on any non-2xx response so a send failure is never silent.
"""
import httpx

from ..config import get_settings

_ENDPOINT = "https://api.resend.com/emails"


class ResendEmailSender:
    def _send(self, to: str, subject: str, html: str) -> None:
        settings = get_settings()
        if not settings.resend_api_key:
            raise RuntimeError("MESHLINK_RESEND_API_KEY not set for resend backend")
        resp = httpx.post(
            _ENDPOINT,
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json={"from": settings.email_from, "to": [to],
                  "subject": subject, "html": html},
            timeout=10.0,
        )
        resp.raise_for_status()

    def send_verification_email(self, to: str, link: str) -> None:
        self._send(
            to, "Verify your MeshLink email",
            f'<p>Confirm your MeshLink account:</p>'
            f'<p><a href="{link}">Verify email</a></p>',
        )

    def send_reset_email(self, to: str, link: str) -> None:
        self._send(
            to, "Reset your MeshLink password",
            f'<p>Reset your MeshLink password:</p>'
            f'<p><a href="{link}">Reset password</a></p>',
        )
