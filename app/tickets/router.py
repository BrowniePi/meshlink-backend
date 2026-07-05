from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import store

router = APIRouter(prefix="/tickets", tags=["tickets"])

# 32-byte Ed25519 public key, hex — matches msg.sender_key in meshlink-core
PUBKEY_PATTERN = r"^[0-9a-fA-F]{64}$"


class PurchaseRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=25,
                          description="Short event ID (kept small so attestation "
                                      "tokens fit the message payload cap)")
    buyer_pubkey: str = Field(pattern=PUBKEY_PATTERN,
                              description="Buyer device Ed25519 public key, 64 hex chars")


class TicketResponse(BaseModel):
    ticket_id: str
    event_id: str
    buyer_pubkey: str
    issued_at: int
    expires_at: int


class ValidityResponse(BaseModel):
    valid: bool
    reason: str | None = None


@router.post("", status_code=201, response_model=TicketResponse)
def purchase_ticket(req: PurchaseRequest) -> TicketResponse:
    """Simulated ticket purchase — no payment processing at Phase 5."""
    ticket = store.create_ticket(req.event_id, req.buyer_pubkey)
    return TicketResponse(**ticket.__dict__)


@router.get("/{ticket_id}/validity", response_model=ValidityResponse)
def check_validity(ticket_id: str, event_id: str) -> ValidityResponse:
    ticket = store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="ticket not found")
    reason = store.validity_failure(ticket, event_id)
    return ValidityResponse(valid=reason is None, reason=reason)
