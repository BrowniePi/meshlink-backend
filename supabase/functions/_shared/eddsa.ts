// Ed25519 compact-JWT helpers shared by the attestation functions.
//
// The token MUST stay byte-compatible with what meshlink-node verifies
// offline (pyjwt, algorithms=["EdDSA"], raw 32-byte organiser public key):
// header {"alg":"EdDSA","typ":"JWT"}, terse claims {sub, eid, iat, exp},
// ~299 bytes total against the mesh's 321-byte payload cap.

import * as ed from "npm:@noble/ed25519@2.1.0";

function base64url(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function encodeSegment(obj: unknown): string {
  return base64url(new TextEncoder().encode(JSON.stringify(obj)));
}

export function organiserSeed(): Uint8Array {
  const hex = Deno.env.get("ORGANISER_KEY_HEX") ?? "";
  if (!/^[0-9a-fA-F]{64}$/.test(hex)) {
    throw new Error("ORGANISER_KEY_HEX secret missing or not 32 bytes of hex");
  }
  return Uint8Array.from(hex.match(/.{2}/g)!.map((b) => parseInt(b, 16)));
}

export async function organiserPublicKeyHex(): Promise<string> {
  const pub = await ed.getPublicKeyAsync(organiserSeed());
  return Array.from(pub).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function signEdDsaJwt(
  claims: Record<string, unknown>,
): Promise<string> {
  const signingInput = `${encodeSegment({ alg: "EdDSA", typ: "JWT" })}.${
    encodeSegment(claims)
  }`;
  const sig = await ed.signAsync(
    new TextEncoder().encode(signingInput),
    organiserSeed(),
  );
  return `${signingInput}.${base64url(sig)}`;
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
