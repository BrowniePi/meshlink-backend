import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..tickets import store
from ..tickets.router import PUBKEY_PATTERN
from . import keys, tokens
from .store import record_attestation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/attestation", tags=["attestation"])


class TokenRequest(BaseModel):
    ticket_id: str
    event_id: str = Field(min_length=1, max_length=25)
    device_pubkey: str = Field(pattern=PUBKEY_PATTERN)


class TokenResponse(BaseModel):
    token: str
    expires_at: int


class PublicKeyResponse(BaseModel):
    public_key: str      # organiser Ed25519 public key, 64 hex chars
    key_algorithm: str = "Ed25519"
    jwt_algorithm: str = "EdDSA"


@router.post("/token", response_model=TokenResponse)
def issue_attestation_token(req: TokenRequest) -> TokenResponse:
    """Exchange a valid ticket + device public key for a signed JWT asserting
    'this public key belongs to a ticket holder for this event'."""
    ticket = store.get_ticket(req.ticket_id)
    if ticket is None:
        logger.warning("token refused: ticket_id=%s not found", req.ticket_id)
        raise HTTPException(status_code=404, detail="ticket not found")
    if reason := store.validity_failure(ticket, req.event_id):
        logger.warning("token refused: ticket_id=%s event_id=%s reason=%s",
                       req.ticket_id, req.event_id, reason)
        raise HTTPException(status_code=403, detail=reason)
    if ticket.buyer_pubkey != req.device_pubkey.lower():
        logger.warning("token refused: ticket_id=%s device_pubkey=%s does not match buyer",
                       req.ticket_id, req.device_pubkey)
        raise HTTPException(
            status_code=403,
            detail="device public key does not match the ticket buyer",
        )

    token = tokens.issue_token(keys.load_or_generate_key(), req.device_pubkey, ticket)
    record_attestation(token, req.device_pubkey, ticket)
    logger.info("token issued: ticket_id=%s event_id=%s device_pubkey=%s "
                "expires_at=%d size=%d bytes",
                req.ticket_id, req.event_id, req.device_pubkey,
                ticket.expires_at, len(token.encode()))
    return TokenResponse(token=token, expires_at=ticket.expires_at)


@router.get("/public-key", response_model=PublicKeyResponse)
def organiser_public_key() -> PublicKeyResponse:
    """Published so nodes can verify attestation tokens offline — the message
    path never requires a call to this backend."""
    pub_hex = keys.public_key_hex(keys.load_or_generate_key())
    logger.info("public key served: %s", pub_hex)
    return PublicKeyResponse(public_key=pub_hex)
