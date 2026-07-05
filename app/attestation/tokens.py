import time

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ..tickets.store import Ticket

# Claim names are deliberately terse (eid, not event_id): the compact JWT is
# carried inside a MeshLink message payload (321-byte cap) when the app
# presents it to a node, so every claim byte counts.
#   sub — device Ed25519 public key, 64 hex chars (== msg.sender_key)
#   eid — event ID the ticket was purchased for
#   iat / exp — issued-at / expiry (Unix seconds); exp mirrors ticket expiry


def issue_token(key: Ed25519PrivateKey, device_pubkey: str, ticket: Ticket) -> str:
    claims = {
        "sub": device_pubkey.lower(),
        "eid": ticket.event_id,
        "iat": int(time.time()),
        "exp": ticket.expires_at,
    }
    return jwt.encode(claims, key, algorithm="EdDSA")
