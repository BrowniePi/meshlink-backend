// POST /functions/v1/push-notify — fan a friend-messaging event out to the
// recipient's devices over FCM. Called by the database (pg_net trigger on
// relay_messages / friend_requests), authenticated by a shared secret header
// (verify_jwt is off — pg_net cannot mint Supabase JWTs).
//
// The push is metadata only: kind + from_user + dedup_key. Message content
// is E2EE ciphertext the server cannot read, so the notification can only
// ever say "new message from @x" — the app fetches and decrypts on open.
//
// Android tokens get a DATA-ONLY message: the app's background handler
// renders the banner itself and reuses dedup_key as the notification id, so
// a copy that already arrived over the mesh replaces rather than duplicates.
// iOS tokens get a visible alert (data-only pushes are not reliably
// delivered to a killed iOS app).
//
// Secrets (supabase secrets set):
//   PUSH_NOTIFY_SECRET   — must match vault secret push_notify_secret
//   FCM_SERVICE_ACCOUNT  — Firebase service-account JSON (one line)

import { createClient } from "npm:@supabase/supabase-js@2";
import { importPKCS8, SignJWT } from "npm:jose@5";
import { json } from "../_shared/eddsa.ts";

interface PushEvent {
  to_user?: string;
  from_user?: string;
  kind?: string;
  dedup_key?: string | null;
}

// FCM OAuth token cache — module scope survives across warm invocations.
let cachedAccessToken: { token: string; expiresAt: number } | null = null;

async function fcmAccessToken(
  sa: { client_email: string; private_key: string; token_uri: string },
): Promise<string> {
  const now = Math.floor(Date.now() / 1000);
  if (cachedAccessToken && cachedAccessToken.expiresAt - 60 > now) {
    return cachedAccessToken.token;
  }
  const key = await importPKCS8(sa.private_key, "RS256");
  const assertion = await new SignJWT({
    scope: "https://www.googleapis.com/auth/firebase.messaging",
  })
    .setProtectedHeader({ alg: "RS256", typ: "JWT" })
    .setIssuer(sa.client_email)
    .setAudience(sa.token_uri)
    .setIssuedAt(now)
    .setExpirationTime(now + 3600)
    .sign(key);
  const resp = await fetch(sa.token_uri, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
      assertion,
    }),
  });
  if (!resp.ok) {
    throw new Error(`FCM token exchange failed: ${resp.status}`);
  }
  const body = await resp.json();
  cachedAccessToken = {
    token: body.access_token,
    expiresAt: now + (body.expires_in ?? 3600),
  };
  return cachedAccessToken.token;
}

function fcmMessage(
  token: string,
  platform: string,
  event: Required<Pick<PushEvent, "kind" | "from_user">> & {
    dedup_key: string;
  },
) {
  const data = {
    kind: event.kind,
    from_user: event.from_user,
    dedup_key: event.dedup_key,
  };
  if (platform === "ios") {
    const title = event.kind === "friend_request"
      ? "Friend request"
      : `New message from @${event.from_user}`;
    const body = event.kind === "friend_request"
      ? `@${event.from_user} wants to be your friend`
      : "Open MeshLink to read it";
    return {
      message: {
        token,
        data,
        notification: { title, body },
        apns: {
          headers: { "apns-priority": "10", "apns-push-type": "alert" },
          payload: { aps: { sound: "default" } },
        },
      },
    };
  }
  // Android: data-only, high priority so the background handler runs now.
  return { message: { token, data, android: { priority: "HIGH" } } };
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ detail: "method not allowed" }, 405);
  const secret = Deno.env.get("PUSH_NOTIFY_SECRET") ?? "";
  if (!secret || req.headers.get("x-push-secret") !== secret) {
    return json({ detail: "unauthorized" }, 401);
  }
  let event: PushEvent;
  try {
    event = await req.json();
  } catch {
    return json({ detail: "invalid json" }, 400);
  }
  const toUser = event.to_user ?? "";
  const fromUser = event.from_user ?? "";
  const kind = event.kind ?? "dm";
  if (!toUser || !fromUser) return json({ detail: "invalid event" }, 422);

  const saRaw = Deno.env.get("FCM_SERVICE_ACCOUNT");
  if (!saRaw) return json({ detail: "FCM not configured" }, 503);
  const sa = JSON.parse(saRaw);

  const supabase = createClient(
    Deno.env.get("SUPABASE_URL")!,
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
  );
  const { data: tokens, error } = await supabase.from("push_tokens")
    .select("token, platform").eq("username", toUser);
  if (error) return json({ detail: error.message }, 500);
  if (!tokens || tokens.length === 0) return json({ sent: 0 });

  const accessToken = await fcmAccessToken(sa);
  const url =
    `https://fcm.googleapis.com/v1/projects/${sa.project_id}/messages:send`;
  let sent = 0;
  for (const row of tokens) {
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(fcmMessage(row.token, row.platform, {
        kind,
        from_user: fromUser,
        dedup_key: event.dedup_key ?? "",
      })),
    });
    if (resp.ok) {
      sent++;
      continue;
    }
    // Dead token (app uninstalled, or the app deleted its token on logout):
    // prune so we stop pushing at it. Other errors are logged and skipped.
    const detail = await resp.text();
    if (resp.status === 404 || detail.includes("UNREGISTERED")) {
      await supabase.from("push_tokens").delete().eq("token", row.token);
    } else {
      console.error(`FCM send failed (${resp.status}): ${detail}`);
    }
  }
  return json({ sent });
});
