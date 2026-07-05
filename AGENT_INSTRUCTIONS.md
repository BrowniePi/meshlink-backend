# Phase 5 instructions — meshlink-app and meshlink-node agent

You are picking up MeshLink **Phase 5 — Backend and Real Ticketing** where the
backend agent left off. Read the Notion pages "Project Overview" and
"Technical Reference" first if you haven't. This file tells you (a) what the
backend now provides, (b) exactly what remains: **task 5** (node-side token
validation), **task 6** (app-side token fetch), the **node half of the
heartbeat task**, and the **milestone demo (task 7)**.

## 1. What the backend agent already built (this repo)

`meshlink-backend` is a FastAPI + SQLite service, all Phase 5 backend tasks
done and tested (19 tests, `pytest` from repo root; see `README.md` to run).

| Endpoint | Behaviour |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `POST /tickets` `{event_id, buyer_pubkey}` | 201 → `{ticket_id, event_id, buyer_pubkey, issued_at, expires_at}`. `buyer_pubkey` = device Ed25519 public key, 64 hex chars. Simulated purchase, no payment. |
| `GET /tickets/{ticket_id}/validity?event_id=…` | `{valid, reason}` (404 if unknown ticket) |
| `POST /attestation/token` `{ticket_id, event_id, device_pubkey}` | 200 → `{token, expires_at}`. 404 unknown ticket; 403 wrong event / expired / `device_pubkey` ≠ ticket buyer. |
| `GET /attestation/public-key` | `{public_key: <64-hex Ed25519>, key_algorithm: "Ed25519", jwt_algorithm: "EdDSA"}` |
| `POST /heartbeat` `{node_id, uptime_s, connected_phone_count, zone_id, batman_peer_count}` | 201, stores with server-side `received_at` |
| `GET /heartbeat/{node_id}/latest` | Most recent heartbeat for a node (404 if none) |

### Attestation token contract (the load-bearing part)

- Compact JWT, **`alg: EdDSA`** (Ed25519), signed by the organiser key this
  backend generates on first use (`var/organiser_key.hex`).
- Claims — deliberately terse so the compact token fits a MeshLink message
  payload (**321-byte cap**; a real token measures ~299 bytes):

  | Claim | Meaning |
  |---|---|
  | `sub` | device Ed25519 public key, 64 hex chars — must equal the sender's `msg.sender_key` (hex) |
  | `eid` | event ID (kept ≤ 25 chars; **do not** add long claims or the token outgrows the cap) |
  | `iat` | issued-at, Unix seconds |
  | `exp` | expiry, Unix seconds (mirrors ticket expiry) |

- Verification is **offline**: fetch the organiser public key once, verify
  every token locally. Nodes must never call the backend on the message path.
- Try the whole chain yourself: run the backend (`uvicorn app.main:app`), then
  `python scripts/demo_ticket_to_token.py`.

## 2. Repo/branch state you must know before starting

- **meshlink-core's Phase 4 work is on the unmerged `Phase4` branch (PR #5)**;
  `main` is still Phase 0 (stubs, no real crypto). Phase 5's
  `check_attestation(msg, sender_key)` signature only exists on that branch.
  Get Phase 4 merged (or branch from it) before task 5 — do not build on
  `main`'s single-arg stub.
- **meshlink-node pins `vendor/meshlink-core` (git submodule) to Phase 0
  `main` (78c6785).** After the Phase4 merge, bump the submodule pin or your
  node will run always-pass stubs no matter what you write.
- meshlink-app's Phase 4 work is merged (`phase4-security-identity`), with
  Python↔Dart parity vectors in `test/fixtures/parity_vectors.json`.

## 3. Task 5 — Replace the Phase 4 attestation stub with real validation (meshlink-node)

Notion card: "Replace Phase 4 attestation stub with real token validation on
node". Locations: `meshlink-core/pipeline/attestation_check.py` (stub body)
and `meshlink-node/node/attestation/token_cache.py` (new).

**How the token reaches the node (agreed contract — implement exactly this):**
the app sends a dedicated **attestation-presentation message**: a new
`msg_type` value whose payload is the compact JWT (ASCII bytes, ≤ 321 fits).
It is a normal signed MeshLink message, so steps 1–6 already authenticate that
the presenter holds the private key for `sender_key`. At step 7:

1. If `msg_type` == attestation-presentation: verify the JWT in the payload —
   EdDSA signature against the organiser public key, `exp` in the future,
   `eid` == the node's configured event ID, and `sub` == hex of
   `msg.sender_key` (rejects stolen tokens). On success cache
   `sender_key → exp` and swallow the message (deliver nowhere, relay per
   spray rules so other nodes learn it too — your call, document it).
2. For every other message: pass step 7 iff `sender_key` is in the cache with
   unexpired `exp`. Otherwise drop with reason
   `"no valid ticket-bound identity token"`.

Implementation notes:

- Organiser public key: fetch `GET /attestation/public-key` **once at node
  startup** and cache to disk (env var override for tests). One backend call
  per boot; zero on the message path.
- JWT verify in Python: `PyJWT` + `cryptography` —
  `jwt.decode(token, Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)), algorithms=["EdDSA"])`.
  Add both deps to meshlink-node (backend already uses the same pair — keep
  versions aligned with this repo's `pyproject.toml`).
- Cache: LRU per Technical Reference (validated-sender cache is the relay-DoS
  mitigation — never re-verify a JWT per message). Evict on `exp`.
- The pipeline itself must not change shape — only the stub body and the new
  `msg_type` handling. The Notion card's DoD explicitly asks you to confirm
  this validated Phase 4's design.
- Required unit tests: valid token passes; expired rejected; wrong-event
  rejected; forged (wrong signer) rejected; `sub` ≠ sender_key rejected;
  unattested sender's normal message dropped at step 7.
- Commit message: `feat: real attestation token validation (replaces Phase 4 stub)`.

## 4. Task 6 — Attestation token fetch flow in app onboarding (meshlink-app)

Notion card: "Add attestation token fetch flow to app onboarding". Locations:
`lib/onboarding/attestation_flow.dart`, `lib/identity/token_storage.dart`.

1. Onboarding calls this backend: `POST /tickets` (simulated purchase binding
   the device's public key — hex of the Phase 4 identity key), then
   `POST /attestation/token` with the same `device_pubkey` and returned
   `ticket_id`. Config for the backend base URL and event ID.
2. Store `{token, expires_at}` locally — reuse the Phase 4 secure storage
   (`flutter_secure_storage`). The app treats the JWT as an **opaque string**;
   it never needs to verify or decode it.
3. After onboarding (and on reconnect to a node), send the
   attestation-presentation message defined in §3 — same `msg_type` value;
   payload = the token's ASCII bytes; signed like any outgoing message.
   "Token attached to outgoing messages" from the Notion card means this
   presentation message, **not** appending the JWT to every chat packet (it
   cannot fit alongside a payload).
4. Error handling per the card's DoD: network failure during fetch → retry
   with backoff or a clear user-facing message; token expired → re-run fetch
   flow ("Event ended" banner case per Technical Reference §8.1).
5. Manual tests per DoD: attested device relays through a task-5 node;
   a device skipping the flow is refused.
6. Commit message: `feat: attestation token fetch flow in onboarding`.

**Coordinate the `msg_type` value:** pick the next free enum value in
`docs/message-format.md` (both copies: core + app), document it there, and use
it in core (Python), node, and app (Dart) identically.

## 5. Heartbeat sender — node half of backend task 4 (meshlink-node)

Backend ingestion is live (§1). Add
`meshlink-node/node/monitoring/heartbeat_sender.py`: every 60 s POST
`/heartbeat` with `{node_id, uptime_s, connected_phone_count, zone_id,
batman_peer_count}` (zone_id from `node/config.py`; peer count from the
backhaul module; phone count from the BLE layer). Fire-and-forget with a
short timeout — heartbeat failure must never affect relay. This is the **only**
node→internet traffic; mesh messages stay local. Test: after two beats,
`GET /heartbeat/{node_id}/latest` returns the second one. Commit:
`feat: node heartbeat sender` (meshlink-node).

## 6. Task 7 — Milestone demo (after tasks 5 + 6)

Runbook is ready at `docs/demos/phase5-attestation-gated-relay.md` — follow
it, fill in each *Evidence* placeholder (success case AND refusal cases),
flip its status to DONE, and commit to meshlink-backend with
`docs: Phase 5 milestone demo — attestation-gated mesh relay`.
`scripts/demo_ticket_to_token.py` already covers steps 1–2.

## 7. Out of scope for Phase 5 (do not build)

WiFi access layer, dynamic zone routing, battery tiers, and any dashboard UI
for the heartbeat data (Phase 6/7). Heartbeats are logged and queryable only.
