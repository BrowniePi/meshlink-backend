// GET /functions/v1/attestation-public-key — the organiser Ed25519 public key
// nodes fetch once at boot to verify attestation JWTs offline. The JSON shape
// is load-bearing for meshlink-node (organiser_key.py expects "public_key" as
// 64 hex chars); do not change it.

import { json, organiserPublicKeyHex } from "../_shared/eddsa.ts";

Deno.serve(async (req) => {
  if (req.method !== "GET") return json({ detail: "method not allowed" }, 405);
  return json({
    public_key: await organiserPublicKeyHex(),
    key_algorithm: "Ed25519",
    jwt_algorithm: "EdDSA",
  });
});
