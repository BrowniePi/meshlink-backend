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

## Tests

```bash
pytest -q
```
