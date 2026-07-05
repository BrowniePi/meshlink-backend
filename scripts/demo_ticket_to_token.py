"""Drive the backend half of the Phase 5 milestone demo.

Simulates a ticket purchase, exchanges it for an attestation token, and
verifies the token offline against the organiser public key — proving the
node-side check never needs to call the backend. Prints the artifacts the
app/node demo steps consume.

Usage: with the backend running (uvicorn app.main:app), run
    python scripts/demo_ticket_to_token.py [--base-url http://127.0.0.1:8000]
"""

import argparse
import json
import secrets
import urllib.request

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

EVENT_ID = "test-event-001"


def call(base: str, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    base = parser.parse_args().base_url

    device_pubkey = secrets.token_hex(32)  # stand-in for the app's real identity key
    print(f"device public key : {device_pubkey}")

    ticket = call(base, "POST", "/tickets",
                  {"event_id": EVENT_ID, "buyer_pubkey": device_pubkey})
    print(f"ticket purchased  : {ticket['ticket_id']} (event {ticket['event_id']})")

    issued = call(base, "POST", "/attestation/token",
                  {"ticket_id": ticket["ticket_id"], "event_id": EVENT_ID,
                   "device_pubkey": device_pubkey})
    token = issued["token"]
    print(f"attestation token : {token}")
    print(f"token size        : {len(token.encode())} bytes (payload cap: 321)")

    pub_hex = call(base, "GET", "/attestation/public-key")["public_key"]
    claims = jwt.decode(
        token,
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)),
        algorithms=["EdDSA"],
    )
    print(f"organiser pubkey  : {pub_hex}")
    print(f"verified offline  : claims={claims}")
    assert claims["sub"] == device_pubkey and claims["eid"] == EVENT_ID
    print("OK — backend half of the Phase 5 demo chain works end-to-end")


if __name__ == "__main__":
    main()
