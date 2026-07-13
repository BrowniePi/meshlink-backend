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

Interactive OpenAPI docs at http://127.0.0.1:8000/docs. `--host 0.0.0.0`
matters for a real demo: phones and nodes reach this machine by its LAN IP
(`ipconfig getifaddr en0`), not localhost.

### Run for a demo event (Friendship branch)

Everything the friendship/directory feature needs, on SQLite, no Docker:

```bash
MESHLINK_ADMIN_TOKEN=change-me \
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Optionally on Postgres, with a second "master" user DB to pull from:

```bash
docker compose up -d          # local-db :5432, master-db :5433
MASTER_DB_URL=postgresql://meshlink:meshlink@127.0.0.1:5433/meshlink_master \
  python scripts/seed_master_db.py   # put some demo users in the master

MESHLINK_DATABASE_URL=postgresql://meshlink:meshlink@127.0.0.1:5432/meshlink \
MASTER_DB_URL=postgresql://meshlink:meshlink@127.0.0.1:5433/meshlink_master \
MESHLINK_ADMIN_TOKEN=change-me \
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Then open `http://<LAN-IP>:8000/noc` and hit **⇩ Fetch live user DB** (it
prompts for the admin token once). The event id itself lives in the tokens
the *ticketing* side mints — pick one (e.g. `meshlink-demo`) and pass the
same value to every node and app build; the directory endpoints are
event-agnostic. See `docs/friendship-directory.md` for schema and
decisions — and note the static admin token is a flagged stopgap.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `MESHLINK_DB` | `var/meshlink.db` | SQLite database file (tickets, heartbeats) |
| `MESHLINK_ORGANISER_KEY` | `var/organiser_key.hex` | Organiser Ed25519 signing key (32-byte seed, hex). Generated on first use with mode 0600. |
| `MESHLINK_TICKET_TTL_S` | `86400` | Ticket validity window from purchase (stands in for event duration + buffer) |
| `MESHLINK_DATABASE_URL` | falls back to `MESHLINK_DB` | User directory + friendships DB: a `postgresql://` URL or a SQLite path |
| `MASTER_DB_URL` | unset (sync disabled) | Master user DB to pull from via `POST /admin/sync-from-master` |
| `MESHLINK_ADMIN_TOKEN` | unset (admin endpoints 503) | Static bearer token for `/admin/*` — a flagged stopgap, see `docs/friendship-directory.md` |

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
| `POST /account` | Register a username + both device public keys (409 on duplicates) |
| `GET /directory/{username}` | Resolve a username to its public keys (apps pin them TOFU) |
| `GET /directory/sync` | Full directory dump — polled by nodes into their offline cache |
| `POST /friendships`, `GET /friendships/{username}` | Best-effort mirror of phone-authoritative friendship state |
| `POST /admin/sync-from-master` | Idempotent pull of the user directory from `MASTER_DB_URL` (Bearer `MESHLINK_ADMIN_TOKEN`) |
| `GET /noc` | NOC dashboard, incl. the "⇩ Fetch live user DB" button (spinner + added/updated counts) |
| `/online/*` + `WS /online/ws` | Online mode: internet-primary friend requests, E2EE message relay (ciphertext only), sealed per-friend location blobs, and realtime push — see `docs/online-mode.md` |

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
