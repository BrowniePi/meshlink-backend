# Online mode — backend half (`app/online`)

The internet-primary counterpart of the mesh flows, added 2026-07. When a
phone has connectivity it makes friends, exchanges DMs, and shares location
through these endpoints; the mesh remains the fallback and the only path
offline. App half: `MeshLink-App/docs/online-mode.md`.

## Design decisions

- **Same FastAPI backend, no new vendor.** WebSocket push + polling REST on
  the existing service (already the auth authority and directory). Render
  free-tier cold starts remain the known weakness.
- **E2EE everywhere.** `relay_messages` and `location_blobs` store sealed
  envelopes the server cannot open — the mesh's sealed-payload crypto reused
  verbatim. The server authenticates *who* (bearer token) and never sees
  *what*.
- **Location is ciphertext, latest-only.** A deliberate relaxation of the
  old "no location on the backend" invariant: one sealed blob per
  (owner, friend), overwritten on every upload, unreadable server-side.
  `tests/test_online.py::test_no_plaintext_location_columns` guards the
  readable-location ban.
- **Push is an optimization, polling is the contract.** Every WS event has a
  polling equivalent; a dropped socket degrades to one poll interval of
  latency, never to loss. Messages sit in `relay_messages` until the client
  acks (which deletes them).

## Endpoints (all bearer-auth via the account access JWT)

| Endpoint | Purpose |
|---|---|
| `POST /online/friend-requests` | Send a request (idempotent while pending; revives a declined one) |
| `GET /online/friend-requests` | My pending requests, incoming + outgoing |
| `POST /online/friend-requests/{from}/accept` | Accept: writes `friendships` state `friends`, returns the friend's keys |
| `POST /online/friend-requests/{from}/decline` | Decline (silent to third parties) |
| `POST /online/messages` | Relay a sealed body to a mutual friend (403 otherwise) |
| `GET /online/messages` | My undelivered inbox |
| `POST /online/messages/ack` | Delete delivered messages (only my own) |
| `PUT /online/location` | Replace ALL my sealed blobs (empty list = revoke everyone) |
| `GET /online/location/{owner}` | The blob `{owner}` sealed for me; a uniform 404 covers not-sharing/unknown |
| `WS /online/ws?token=` | Push channel: `message`, `friend_request`, `friend_accept`, `friend_decline` events |

## Relay body format

`ciphertext` is base64 of `[1-byte msgType][mesh wire payload]` — the exact
sealed payloads the mesh carries (`0x0D` DIRECT_MESSAGE, `0x08`
FRIEND_ACCEPT for capability-token delivery), so both transports share one
codec and one decode path app-side.

## Known gaps (flagged, not hidden)

- No rate limiting on `/online/*` yet — same hardening bucket as the static
  admin token.
- The WS hub is in-process; a second worker/replica would need a shared
  bus. Fine at current scale, revisit before horizontal scaling.
- Sender authenticity online is the account bearer token (server-attested
  `from_user`), not the mesh's Ed25519 envelope signature. Content secrecy
  is unchanged (sealed to the recipient's X25519 key).
