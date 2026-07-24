# MeshLink backend

MeshLink uses Supabase as its authoritative online backend and a small
venue-local service for offline store-and-forward.

## Components

- `supabase/` — schema, RLS policies, friendship RPCs, realtime tables,
  seeds, and ticket/attestation Edge Functions.
- `venue/` — the backend reached through a MeshLink node when a phone has no
  internet. It exposes the same Supabase-shaped routes, stores mutations in
  SQLite, and replays its outbox to Supabase when its uplink returns.

The retired hosted FastAPI application was removed after the Supabase
migration. `venue/` still uses FastAPI and must remain: it serves the app's
offline node-proxy channel.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

For Supabase deployment and environment setup, see
[`docs/supabase-migration.md`](docs/supabase-migration.md).

## Run the venue-local service

```bash
VENUE_SUPABASE_URL=https://<project>.supabase.co \
VENUE_SUPABASE_ANON_KEY=<anon-key> \
VENUE_SERVICE_ROLE_KEY=<service-role-key> \
VENUE_DB=var/venue.db \
uvicorn venue.main:app --host 0.0.0.0 --port 8000
```

The node's `MESHLINK_BACKEND_URL` should point to this service. Phones send
authenticated Supabase-shaped requests through the node's `MLBP1` channel.

Optional variables:

- `VENUE_SYNC_INTERVAL_S` — outbox replay/pull interval, default 30 seconds.
- `VENUE_ORGANISER_KEY_HEX` — enables offline ticket and attestation minting.
- `VENUE_SUPABASE_JWT_SECRET` — legacy HS256 validation fallback.
- `VENUE_NOC_TOKEN` — operator token for the NOC portal; unset disables it.
- `VENUE_HEARTBEAT_RETAIN` — beats kept per node locally, default 50.

## NOC portal

Nodes post v2 heartbeats to `POST /heartbeat`
([`heartbeat-payload.md`](heartbeat-payload.md)). Each beat is stored locally
*and* queued for the Supabase `heartbeats` table, so the operator portal renders
whether or not the venue has an uplink.

```bash
VENUE_NOC_TOKEN=<operator-token> uvicorn venue.main:app --port 8000
open 'http://127.0.0.1:8000/noc?token=<operator-token>'
```

The token is accepted as `?token=`, a bearer header, or the cookie the portal
sets on first load. `/noc`, `/api/*` and `/admin/*` are exempt from the
pass-through proxy — they are venue-local routes with no Supabase equivalent.

- **Fleet view** — nodes grouped by zone, online/stale/offline from the
  backend's receive time (node clocks drift), with a per-node detail drawer.
- **Database panel** — the ticket and attestation audit logs.
- **Fetch live user DB** — pulls the master directory into the local
  node-syncable copy, reporting added/updated/unchanged. Upserts rather than
  replacing, so the directory is never briefly empty while phones read it.

To see it with data, seed a demo fleet against a running service:

```bash
python scripts/seed_noc_demo.py --base-url http://127.0.0.1:8000
```

## Tests

```bash
pytest -q
```
