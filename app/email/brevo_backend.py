"""Production email backend: sends via the Brevo (Sendinblue) HTTP API.

Requires MESHLINK_BREVO_API_KEY and a verified sender for MESHLINK_EMAIL_FROM
(single sender verification — no domain required; dev uses the console
backend). Raises on any non-2xx response so a send failure is never silent.
"""
import httpx

from ..config import get_settings

_ENDPOINT = "https://api.brevo.com/v3/smtp/email"


class BrevoEmailSender:
    def _send(self, to: str, subject: str, html: str) -> None:
        settings = get_settings()
        if not settings.brevo_api_key:
            raise RuntimeError("MESHLINK_BREVO_API_KEY not set for brevo backend")
        resp = httpx.post(
            _ENDPOINT,
            headers={"api-key": settings.brevo_api_key,
                     "Accept": "application/json"},
            json={"sender": {"email": settings.email_from},
                  "to": [{"email": to}],
                  "subject": subject, "htmlContent": html},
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
