// POST /functions/v1/tickets — simulated ticket purchase (no payment), the
// entry point of the ticket -> attestation-token chain. Replaces the old
// FastAPI POST /tickets; tickets are now durable rows instead of ephemeral
// SQLite on Render.

import { createClient } from "npm:@supabase/supabase-js@2";
import { json } from "../_shared/eddsa.ts";

const TICKET_TTL_S = Number(Deno.env.get("TICKET_TTL_S") ?? "86400");

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ detail: "method not allowed" }, 405);
  let body: { event_id?: string; buyer_pubkey?: string };
  try {
    body = await req.json();
  } catch {
    return json({ detail: "invalid json" }, 400);
  }
  const eventId = body.event_id ?? "";
  const buyerPubkey = (body.buyer_pubkey ?? "").toLowerCase();
  if (eventId.length < 1 || eventId.length > 25) {
    return json({ detail: "invalid event_id" }, 422);
  }
  if (!/^[0-9a-f]{64}$/.test(buyerPubkey)) {
    return json({ detail: "invalid buyer_pubkey" }, 422);
  }

  const now = Math.floor(Date.now() / 1000);
  const ticket = {
    ticket_id: crypto.randomUUID().replaceAll("-", ""),
    event_id: eventId,
    buyer_pubkey: buyerPubkey,
    issued_at: now,
    expires_at: now + TICKET_TTL_S,
  };
  const supabase = createClient(
    Deno.env.get("SUPABASE_URL")!,
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
  );
  const { error } = await supabase.from("tickets").insert(ticket);
  if (error) return json({ detail: error.message }, 500);
  return json(ticket, 201);
});
