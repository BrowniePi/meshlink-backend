"""Dev email backend: logs the message (including the link) at INFO instead of
sending anything, so the verify/reset flow works without an email provider."""
import logging

from ..config import get_settings

logger = logging.getLogger(__name__)


class ConsoleEmailSender:
    def _log(self, to: str, subject: str, link: str) -> None:
        settings = get_settings()
        logger.info(
            "[email:console] from=%s to=%s subject=%s\n  %s",
            settings.email_from, to, subject, link,
        )

    def send_verification_email(self, to: str, link: str) -> None:
        self._log(to, "Verify your MeshLink email", link)

    def send_reset_email(self, to: str, link: str) -> None:
        self._log(to, "Reset your MeshLink password", link)
