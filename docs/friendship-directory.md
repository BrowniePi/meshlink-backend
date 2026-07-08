# Accounts, User Directory, and Master-DB Sync (Phase 5 extension)

Backend half of the friends + node-served-location feature. The backend
holds **identity and social graph only** — no location is ever stored here
or in the master DB (`tests/test_directory.py::test_no_location_columns_anywhere`
guards this). Location lives on phones and, latest-coordinate-only, on nodes.

## Endpoints

| Endpoint | Behaviour |
|---|---|
| `POST /account` | Register `{username, curve25519_pub, ed25519_pub}`. 409 on duplicate username. No password — the device keypair *is* the credential (possession proven on the mesh at pipeline step 6; ticket binding is the existing attestation flow). |
| `GET /directory/{username}` | Resolve a username to its public keys (TOFU pinning happens app-side). |
| `GET /directory/sync?event_id=` | Bulk pull for the node's offline-capable directory cache. `event_id` accepted but unused (accounts are not event-scoped). |
| `POST /friendships`, `GET /friendships/{username}` | Mirror of phone-authoritative friendship state (canonical ordered pair, per-side `*_shares_loc` flags). The backend never decides consent. |
| `POST /admin/sync-from-master` | Pull the live user directory from `MASTER_DB_URL` into the local node-syncable copy. Idempotent upsert; additive (walk-up users registered locally survive). Called by the NOC button. |

## Two-database model

Local copy: `MESHLINK_DATABASE_URL` (Postgres in deployment, falls back to
the existing SQLite file for dev/tests). Master: `MASTER_DB_URL`.
`docker-compose.yml` provides both Postgres instances;
`scripts/seed_master_db.py` seeds the master for demos. The directory module
speaks both drivers through `app/directory/dbx.py`.

Schema deviations from the planning sketch, deliberate: pubkeys are hex
`TEXT` (repo convention, driver-neutral) instead of `BYTEA`; timestamps are
`INTEGER` Unix seconds instead of `TIMESTAMPTZ`. Alembic was not introduced —
the repo's existing idempotent-DDL pattern covers two small tables.

## NOC dashboard

"⇩ Fetch live user DB" button on `/noc`: POSTs the sync endpoint, disables
itself while syncing, then reports rows added/updated/unchanged and the sync
timestamp in the header status pill.

## ⚠ Auth — needs hardening

No NOC auth mechanism existed, so `/admin/sync-from-master` is guarded by a
**static bearer token from `MESHLINK_ADMIN_TOKEN`** (portal stores it in
localStorage after prompting once). This is a stopgap for the bench/pilot
only. Before any internet-reachable deployment: real operator auth, HTTPS,
and rate limiting on `/account` (username squatting).
