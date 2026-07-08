import time
from contextlib import closing

from ..db import connect
from ..tickets.store import Ticket


def record_attestation(token: str, device_pubkey: str, ticket: Ticket) -> None:
    """Append an issued attestation token to the audit log (see the
    `attestations` table). Every token the backend mints is recorded so the
    NOC portal can show a durable trail of what was issued to whom."""
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO attestations ("
            " ticket_id, event_id, device_pubkey, token, token_bytes,"
            " issued_at, expires_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                ticket.ticket_id, ticket.event_id, device_pubkey.lower(),
                token, len(token.encode()), int(time.time()), ticket.expires_at,
            ),
        )
