# Supabase migration (alt-backend)

This branch replaces the Render-hosted FastAPI + Postgres service with a
backend-less Supabase architecture. The FastAPI app under `app/` is kept for
reference and for the venue-local service that reuses its domain rules, but it
is no longer deployed — the phones and nodes talk to Supabase directly.

## Why

Render's free tier spins the FastAPI process down; every first request after
idle ate a ~50 s cold start (the app carried a 75 s auth timeout just to wait
it out). Supabase's database and auth are always-on: there is no per-request
cold start left in the system. Two old bugs disappear as a side effect:

- tickets/heartbeats/attestations lived in **ephemeral SQLite** on Render and
  vanished on every redeploy — they are durable Postgres tables now;
- the Ed25519 organiser key lived on Render's ephemeral disk, so a redeploy
  silently invalidated every session and attestation token — it is a Supabase
  secret now.

## What lives where

| Piece | Replaces | Location |
|---|---|---|
| Schema + RLS + RPCs | FastAPI handlers + Postgres/SQLite | `supabase/migrations/20260713000000_init.sql` |
| Events seed | `MESHLINK_EVENTS` env | `supabase/seed.sql` |
| Ticket purchase | `POST /tickets` | `supabase/functions/tickets/` |
| Attestation minting | `POST /attestation/token` | `supabase/functions/attestation-token/` |
| Organiser public key | `GET /attestation/public-key` | `supabase/functions/attestation-public-key/` |
| Auth (signup/login/refresh/verify/reset) | `/auth/*` | Supabase GoTrue (no code here) |
| Realtime push | `/online/ws` WebSocket | Supabase Realtime (`relay_messages`, `friend_requests`) |
| Venue-local backend + sync | (new) | `venue/` |
| Free-tier keepalive | — | `.github/workflows/supabase-keepalive.yml` |

Contract mapping (old endpoint → new call):

| Old | New |
|---|---|
| `POST /auth/signup` | `POST /auth/v1/signup` with `data={username, curve25519_pub, ed25519_pub}` (trigger creates the `profiles` row) |
| `POST /auth/login` | `POST /auth/v1/token?grant_type=password`, then the app PATCHes its `profiles` row to rebind device keys |
| `POST /auth/refresh` | `POST /auth/v1/token?grant_type=refresh_token` |
| `POST /auth/verify-email` | `POST /auth/v1/verify` (email + 6-digit OTP; customize the email template to include `{{ .Token }}`) |
| `POST /auth/resend-verification` | `POST /auth/v1/resend` |
| `POST /auth/request-password-reset` | `POST /auth/v1/recover` |
| `POST /auth/reset-password` | `POST /auth/v1/verify` (type `recovery`) + `PUT /auth/v1/user` |
| `GET /directory/{username}` | `GET /rest/v1/directory?username=eq.{username}` |
| `GET /directory/sync` | `GET /rest/v1/directory` (nodes) |
| `POST /friendships` | `POST /rest/v1/rpc/mirror_friendship` |
| `GET /friendships/{me}` | `GET /rest/v1/friendships` (RLS scopes to caller) |
| `POST /online/friend-requests` | `POST /rest/v1/rpc/send_friend_request` |
| `GET /online/friend-requests` | `POST /rest/v1/rpc/get_friend_requests` |
| `.../accept`, `.../decline` | `rpc/accept_friend_request`, `rpc/decline_friend_request` |
| `POST /online/messages` | `POST /rest/v1/rpc/send_message` |
| `GET /online/messages` | `GET /rest/v1/relay_messages?order=created_at.asc,id.asc` |
| `POST /online/messages/ack` | `POST /rest/v1/rpc/ack_messages` |
| `PUT /online/location` | `POST /rest/v1/rpc/put_location_blobs` |
| `GET /online/location/{owner}` | `POST /rest/v1/rpc/get_location` |
| `POST /tickets` | `POST /functions/v1/tickets` |
| `POST /attestation/token` | `POST /functions/v1/attestation-token` |
| `GET /attestation/public-key` | `GET /functions/v1/attestation-public-key` |
| `GET /events` | `GET /rest/v1/events` |
| `POST /heartbeat` | `POST /rest/v1/heartbeats` (body `{node_id, payload}`) |

RPC errors use PostgREST's PTxxx mapping, so status codes match the old API
(404 unknown username, 409 already friends, 403 not friends, uniform 404 for
location). Invariants preserved: lowercase hex keys, canonical friendship
pair with share flags traveling on flip, accept preserving prior share flags,
ack = hard delete scoped to the recipient, location upload = replace-all,
enumeration-safe auth flows (GoTrue's own behaviour).

## One-time project setup

1. Create a Supabase project. In **Auth → Sign In / Up**, keep email
   confirmation ON. In **Auth → Emails**, edit the *Confirm signup* and
   *Reset password* templates to include the `{{ .Token }}` 6-digit code —
   the app's verify/reset screens take a code, not a deep link. Configure
   custom SMTP (e.g. Brevo) for real volume; the built-in sender is a few
   mails per hour.
2. `supabase link --project-ref <ref> && supabase db push` (applies the
   migration), then `psql ... -f supabase/seed.sql` or add events by hand.
3. `supabase secrets set ORGANISER_KEY_HEX=<64-hex Ed25519 seed>` (reuse the
   contents of the old `var/organiser_key.hex` if you want previously issued
   attestations to stay valid) and deploy:
   `supabase functions deploy tickets attestation-token attestation-public-key`.
4. Add `SUPABASE_URL` + `SUPABASE_ANON_KEY` repo secrets for the keepalive
   workflow.
5. Point the app/node at the project:
   app `--dart-define=MESHLINK_SUPABASE_URL=... MESHLINK_SUPABASE_ANON_KEY=...`,
   node `MESHLINK_BACKEND_URL=https://<ref>.supabase.co` +
   `MESHLINK_SUPABASE_ANON_KEY=...`.

## Venue-local backend (`venue/`)

`uvicorn venue.main:app --port 8000` on the venue machine
(`10.77.0.254` on the batman mesh). Env:

- `VENUE_SUPABASE_URL`, `VENUE_SUPABASE_ANON_KEY`, `VENUE_SERVICE_ROLE_KEY`
- `VENUE_DB` (SQLite path), `VENUE_SYNC_INTERVAL_S` (default 30)
- `VENUE_ORGANISER_KEY_HEX` (optional: enables offline ticket/attestation
  issuance at the venue)
- `VENUE_SUPABASE_JWT_SECRET` (only for legacy HS256 projects)

Online it is a transparent proxy; offline it serves the store-and-forward
subset locally, verifies phone JWTs against the cached JWKS, and queues
writes in an outbox replayed to Supabase when the uplink returns
(messages append-only, location latest-wins, friend-request resolves only
apply to still-pending rows). Offline signup/login/refresh is impossible by
design — a phone whose token expires falls back to mesh-only.

Point the node's `MESHLINK_BACKEND_URL` at the venue service to get
store-and-forward through outages; point it straight at Supabase if the venue
box doesn't exist.

## Verification done on this branch

- `pytest tests/venue` (28 tests: domain semantics, JWKS auth, outbox replay
  shapes/ordering, offline API flows) and the pre-existing suite still green.
- The migration + seed applied to a real Postgres 16 with a stubbed `auth`
  schema; signup trigger, every RPC, error SQLSTATEs, and RLS grants
  exercised end-to-end (see commit message).
- Edge Functions are not runnable here (no Deno); they are small and mirror
  the tested FastAPI logic 1:1 — verify with `supabase functions serve` on
  first deploy.
