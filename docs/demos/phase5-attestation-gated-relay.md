# Phase 5 milestone demo — attestation-gated mesh relay

> **Status: DONE — executed 2026-07-06** on a single Mac: this backend
> (uvicorn, port 8000) + two `meshlink-node` NodeRelay processes joined by the
> real BatmanBackhaul UDP path on loopback (the Phase 3 Mac dev-node pattern),
> driven by `meshlink-node/scripts/demo_phase5_attestation.py`. Scripted
> devices stand in for phones at the BLE edge (real meshlink-core identities
> and Ed25519 signing — the same code path the app uses); everything from the
> pipeline inward is production code. An on-phone re-run of steps 4–5 with the
> meshlink-app onboarding build is the remaining hardware pass.

## What this demo proves

A test ticket purchase produces an attestation token; only a device holding a
valid token can relay messages through the Phase 3/4 multi-node mesh; a device
without one (or with an invalid/expired one) is refused at relay pipeline
step 7. This closes the Sybil-resistance gap left open at the end of Phase 4:
minting a relay-capable identity now costs a ticket.

## Prerequisites

- `meshlink-backend` running (`uvicorn app.main:app`) and reachable from the
  phones and nodes.
- The Phase 3 multi-node mesh up (2–3 nodes with batman-adv backhaul).
- `meshlink-node` running **real** attestation validation (task 5 complete —
  organiser public key fetched at startup, JWT verified per sender).
- `meshlink-app` with the onboarding token fetch flow (task 6 complete) on
  Device A; Device B runs the same app build but **skips** the token flow.

## Steps

1. **Purchase a test ticket + fetch a token (backend half, scriptable now):**
   `python scripts/demo_ticket_to_token.py` — or click through the app's
   onboarding on Device A for the full flow. Record the ticket ID and token.

   *Evidence:* `[x]` terminal capture:

   ```
   device public key : 5fad7b66696339bfe6bd603a0036e049009762aa6690b316fe35dd48081017c0
   ticket purchased  : 14d07957e9c74bddb8a8f2271663efc8 (event test-event-001)
   attestation token : eyJhbGciOiJFZERTQSIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI1ZmFkN2I2NjY5NjMzOWJmZTZiZDYwM2EwMDM2ZTA0OTAwOTc2MmFhNjY5MGIzMTZmZTM1ZGQ0ODA4MTAxN2MwIiwiZWlkIjoidGVzdC1ldmVudC0wMDEiLCJpYXQiOjE3ODMyNzk2MTcsImV4cCI6MTc4MzM2NjAxN30.JwxwMzcm3H980YmNcXKtIToNiEcnnT56U9stytf1UPbNrFziUZkoqr3ek21w5X8Hw4Y-nqnQI6cJp-A6So_BCQ
   token size        : 299 bytes (payload cap: 321)
   ```

2. **Confirm the token verifies offline** against `GET /attestation/public-key`
   (the script does this automatically).

   *Evidence:* `[x]` script output:

   ```
   organiser pubkey  : 434e9d8579dadc7325279531fb5b8a165dc1cb343f4b7ae123f8cc90e42f5aa9
   verified offline  : claims={'sub': '5fad7b66…17c0', 'eid': 'test-event-001', 'iat': 1783279617, 'exp': 1783366017}
   OK — backend half of the Phase 5 demo chain works end-to-end
   ```

3. **Confirm nodes fetched the organiser public key at startup** (node log
   line, one backend call per node, none on the message path).

   *Evidence:* `[x]` node log excerpts — exactly one fetch per node boot:

   ```
   node 1: 00:57:09,807 INFO meshlink.attestation: organiser public key fetched from http://127.0.0.1:8000/attestation/public-key (cached to …/organiser_pubkey.hex): 434e9d85…2f5aa9
   node 2: 00:57:09,937 INFO meshlink.attestation: organiser public key fetched from http://127.0.0.1:8000/attestation/public-key (cached to …/organiser_pubkey.hex): 434e9d85…2f5aa9
   ```

4. **Attested relay succeeds:** Device A (valid token) sends a message that
   crosses the multi-node mesh and arrives at a receiver on another node.

   *Evidence:* `[x]` node logs (scripted-device run; on-phone screenshots
   pending hardware). Device A presents its token to node 1; node 1 caches the
   sender, swallows the presentation, and spreads it over the backhaul so
   node 2 learns it too; A's text then relays node 1 → node 2 → phone C:

   ```
   node 1: 00:57:11,844 accepted msg 572b8348 from phoneA: 'eyJhbGciOiJFZERTQSIs…'
   node 1: 00:57:11,844 forwarded 438-byte packet to all nodes via ('127.0.0.1', 19802)
   node 1: 00:57:11,844 attestation presentation from phoneA accepted — sender d80ee4aa947ffa68 cached, not delivered to phones
   node 2: 00:57:11,847 attestation presentation from backhaul:127.0.0.1:19801 accepted — sender d80ee4aa947ffa68 cached, not delivered to phones
   node 1: 00:57:12,851 accepted msg 9b956180 from phoneA: 'Meet at south gate (Phase 5 demo)'
   node 2: 00:57:12,853 accepted msg 9b956180 from backhaul:127.0.0.1:19801: 'Meet at south gate (Phase 5 demo)'
   node 2: 00:57:12,853 phone phoneC received 172-byte packet
   node 2: 00:57:24,944 node2 summary: phoneC received 1 text packet(s): ['Meet at south gate (Phase 5 demo)']
   ```

5. **Unattested relay refused:** Device B (no token) sends; the node drops at
   pipeline step 7 with the attestation drop reason. Repeat with a
   deliberately expired or forged token if time allows.

   *Evidence:* `[x]` node 1 log — every refusal case from the table below:

   ```
   00:57:13,857 drop from phoneB: no valid ticket-bound identity token
   00:57:13,866 drop from phoneB: attestation token expired
   00:57:13,868 drop from phoneB: attestation token for wrong event
   00:57:13,870 drop from phoneB: attestation token signature invalid
   00:57:13,873 drop from phoneB: attestation token subject mismatch
   00:57:13,875 drop from phoneB: no valid ticket-bound identity token   ← retry after failed presentations
   ```

6. **Summary:** one paragraph explicitly noting the Sybil-resistance gap from
   Phase 4 is now closed.

   *Evidence:* `[x]` Phase 4 gave every message a real Ed25519 signature but
   left step 7 as an always-pass stub, so identities remained free to mint —
   per-key rate limiting was defeatable and Sybil flooding stayed possible.
   This demo shows that gap closed: an identity earns relay service only by
   presenting an EdDSA attestation token that the organiser's backend issued
   against a purchased ticket and that names that identity's public key as
   its subject. Nodes verified the token entirely offline (one key fetch per
   boot, zero backend calls on the message path), cached the validated sender
   until the token's expiry, spread the presentation across the mesh so the
   whole backbone learned it, and refused everything else — no token, expired
   token, wrong event, non-organiser signer, and a stolen token bound to a
   different key were all dropped at step 7 with distinct reasons. A Sybil
   identity now costs a ticket, which is the economic anchor the Phase 4
   design deferred to Phase 5. The Phase 4 claim also held in practice: only
   the stub body was replaced — the pipeline's shape, ordering, and
   `check_attestation(msg, sender_key)` signature needed no restructuring.

## Refusal cases to capture in step 5

| Case | Expected drop reason at step 7 | Seen |
|---|---|---|
| No token ever presented | no valid ticket-bound identity token | ✅ |
| Expired token | attestation token expired | ✅ |
| Token for a different event | attestation token for wrong event | ✅ |
| Token signed by a non-organiser key | attestation token signature invalid | ✅ |
| Token whose `sub` ≠ message `sender_key` | attestation token subject mismatch | ✅ |

## Bonus: heartbeat chain (backend task 4, node half)

The demo node ran the Phase 5 heartbeat sender at a 1 s interval; after
several beats, `GET /heartbeat/demo-node-1/latest` returned the most recent
one with the server-side `received_at`:

```
00:57:10,834 heartbeat sent: {'node_id': 'demo-node-1', 'uptime_s': 1, 'connected_phone_count': 2, 'zone_id': 1, 'batman_peer_count': 1}
…
00:57:15,896 heartbeat sent: {'node_id': 'demo-node-1', 'uptime_s': 6, …}
GET /heartbeat/demo-node-1/latest →
{'node_id': 'demo-node-1', 'uptime_s': 6, 'connected_phone_count': 2, 'zone_id': 1, 'batman_peer_count': 1, 'received_at': 1783279635}
```
