# Phase 5 milestone demo — attestation-gated mesh relay

> **Status: RUNBOOK — demo not yet executed.** The backend half (steps 1–3) is
> implemented and scriptable today. Steps 4–6 require the `meshlink-app` token
> fetch flow and the `meshlink-node` real attestation validation (Phase 5
> tasks 5 and 6). Replace each *Evidence* placeholder when the demo is run,
> then change this status line to DONE.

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

   *Evidence:* `[ ]` terminal capture / app screenshot — pending
2. **Confirm the token verifies offline** against `GET /attestation/public-key`
   (the script does this automatically).

   *Evidence:* `[ ]` script output — pending
3. **Confirm nodes fetched the organiser public key at startup** (node log
   line, one backend call per node, none on the message path).

   *Evidence:* `[ ]` node log excerpt — pending
4. **Attested relay succeeds:** Device A (valid token) sends a message that
   crosses the multi-node mesh and arrives at a receiver on another node.

   *Evidence:* `[ ]` screenshots/recording of both devices + node logs — pending
5. **Unattested relay refused:** Device B (no token) sends; the node drops at
   pipeline step 7 with the attestation drop reason. Repeat with a
   deliberately expired or forged token if time allows.

   *Evidence:* `[ ]` node log showing step-7 drop reason — pending
6. **Summary:** one paragraph explicitly noting the Sybil-resistance gap from
   Phase 4 is now closed.

   *Evidence:* `[ ]` written summary — pending

## Refusal cases to capture in step 5

| Case | Expected drop reason at step 7 |
|---|---|
| No token ever presented | no valid ticket-bound identity token |
| Expired token | attestation token expired |
| Token for a different event | attestation token for wrong event |
| Token signed by a non-organiser key | attestation token signature invalid |
| Token whose `sub` ≠ message `sender_key` | attestation token subject mismatch |
