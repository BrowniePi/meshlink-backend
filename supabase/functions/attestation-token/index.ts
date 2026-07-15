// POST /functions/v1/attestation-token — validates a ticket and mints the
// EdDSA attestation JWT the app presents into the mesh (verified offline by
// nodes against the organiser public key). Replaces POST /attestation/token.

import { createClient } from "npm:@supabase/supabase-js@2";
import { json, signEdDsaJwt } from "../_shared/eddsa.ts";

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ detail: "method not allowed" }, 405);
  let body: { ticket_id?: string; event_id?: string; device_pubkey?: string };
  try {
    body = await req.json();
  } catch {
    return json({ detail: "invalid json" }, 400);
  }
  const ticketId = body.ticket_id ?? "";
  const eventId = body.event_id ?? "";
  const devicePubkey = (body.device_pubkey ?? "").toLowerCase();
  if (!ticketId || eventId.length < 1 || eventId.length > 25) {
    return json({ detail: "invalid request" }, 422);
  }
  if (!/^[0-9a-f]{64}$/.test(devicePubkey)) {
    return json({ detail: "invalid device_pubkey" }, 422);
  }

  const supabase = createClient(
    Deno.env.get("SUPABASE_URL")!,
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
  );
  const { data: ticket, error } = await supabase.from("tickets")
    .select("ticket_id, event_id, buyer_pubkey, issued_at, expires_at")
    .eq("ticket_id", ticketId).maybeSingle();
  if (error) return json({ detail: error.message }, 500);
  if (!ticket) return json({ detail: "ticket not found" }, 404);

  const now = Math.floor(Date.now() / 1000);
  if (ticket.event_id !== eventId) {
    return json({ detail: "ticket is for a different event" }, 403);
  }
  if (ticket.expires_at <= now) {
    return json({ detail: "ticket expired" }, 403);
  }
  if (ticket.buyer_pubkey !== devicePubkey) {
    return json({ detail: "device public key does not match the ticket buyer" }, 403);
  }

  // Claims stay terse (eid, not event_id): the compact JWT rides inside a
  // MeshLink message payload capped at 321 bytes.
  const token = await signEdDsaJwt({
    sub: devicePubkey,
    eid: ticket.event_id,
    iat: now,
    exp: ticket.expires_at,
  });

  const { error: auditError } = await supabase.from("attestations").insert({
    ticket_id: ticket.ticket_id,
    event_id: ticket.event_id,
    device_pubkey: devicePubkey,
    token,
    token_bytes: token.length,
    issued_at: now,
    expires_at: ticket.expires_at,
  });
  if (auditError) return json({ detail: auditError.message }, 500);

  return json({ token, expires_at: ticket.expires_at });
});
