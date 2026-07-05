import time
import uuid
from contextlib import closing
from dataclasses import dataclass

from ..config import get_settings
from ..db import connect


@dataclass(frozen=True)
class Ticket:
    ticket_id: str
    event_id: str
    buyer_pubkey: str
    issued_at: int
    expires_at: int


def create_ticket(event_id: str, buyer_pubkey: str) -> Ticket:
    now = int(time.time())
    ticket = Ticket(
        ticket_id=uuid.uuid4().hex,
        event_id=event_id,
        buyer_pubkey=buyer_pubkey.lower(),
        issued_at=now,
        expires_at=now + get_settings().ticket_ttl_s,
    )
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO tickets VALUES (?, ?, ?, ?, ?)",
            (ticket.ticket_id, ticket.event_id, ticket.buyer_pubkey,
             ticket.issued_at, ticket.expires_at),
        )
    return ticket


def get_ticket(ticket_id: str) -> Ticket | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
    return Ticket(**row) if row else None


def validity_failure(ticket: Ticket | None, event_id: str) -> str | None:
    """Why a ticket is not valid for the claimed event, or None if it is."""
    if ticket is None:
        return "ticket not found"
    if ticket.event_id != event_id:
        return "ticket is for a different event"
    if ticket.expires_at <= int(time.time()):
        return "ticket expired"
    return None
