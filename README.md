# meshlink-backend

MeshLink Phase 5 backend — the minimal ticketing + attestation service that
closes the Sybil-resistance gap. It issues test tickets, mints Ed25519-signed
JWT attestation tokens ("this public key belongs to a ticket holder for this
event"), and ingests node heartbeats. Consumed by `meshlink-app` (token fetch
at onboarding) and `meshlink-node` (token validation at relay pipeline step 7,
replacing the Phase 4 always-pass stub).

## Stack

FastAPI + SQLite (stdlib `sqlite3`) + PyJWT/`cryptography` (EdDSA). Python
matches the rest of the MeshLink stack (`meshlink-core`, `meshlink-node`).

## Setup

```
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run locally

```
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Interactive OpenAPI docs at http://127.0.0.1:8000/docs.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `MESHLINK_DB` | `var/meshlink.db` | SQLite database file |
| `MESHLINK_ORGANISER_KEY` | `var/organiser_key.hex` | Organiser Ed25519 signing key (32-byte seed, hex). Generated on first use with mode 0600. |
| `MESHLINK_TICKET_TTL_S` | `86400` | Ticket validity window from purchase (stands in for event duration + buffer) |

`var/` is git-ignored runtime state; both files are created on demand.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `POST /tickets` | "Purchase" a test ticket (event ID + buyer device public key) |
| `GET /tickets/{ticket_id}/validity?event_id=…` | Check a ticket exists, matches the event, and is unexpired |
| `POST /attestation/token` | Exchange a valid ticket + device public key for a signed JWT attestation token |
| `GET /attestation/public-key` | Organiser Ed25519 public key (hex) for offline token verification |
| `POST /heartbeat` | Node heartbeat ingestion (uptime, phone count, zone, batman-adv peers) |
| `GET /heartbeat/{node_id}/latest` | Most recent heartbeat from a node |

### Attestation token format

Compact JWT, `alg: EdDSA` (Ed25519), signed with the organiser key. Claims are
deliberately terse so the whole compact token fits inside a MeshLink message
payload (321-byte cap — see `docs/message-format.md` in `meshlink-core`):

```json
{"sub": "<64-hex device public key>", "eid": "<event id>", "iat": 1751800000, "exp": 1751886400}
```

Anyone holding the organiser public key can verify a token offline — nodes
never need to call the backend on the message path. Keep event IDs short
(≤ ~25 chars) or the compact token outgrows the payload cap.

### Organiser key management (Phase 5 scope)

One Ed25519 keypair per deployment, generated on first use and stored as a
hex seed file readable only by the service user (0600). Production-grade key
management (HSM/KMS, rotation, per-event keys) is deliberately deferred.

## Tests

```
pytest
```
