# Push notifications — backend half

Added with the online-messaging rework (2026-07). App half:
`MeshLink-App/docs/notifications.md`.

## Pipeline

```
send_message RPC ──insert──▶ relay_messages
                                 │  AFTER INSERT trigger (relay_messages_notify)
                                 ▼
                push_notify() ─── pg_net async POST ──▶ Edge Function push-notify
                                 │                        │ service-role read
                                 ▼                        ▼
                       (no-op until Vault         push_tokens (per-device FCM
                        secrets configured)        registration tokens)
                                                          │ FCM HTTP v1
                                                          ▼
                                                   recipient's devices
```

Friend requests ride the same path via the `friend_requests_notify` trigger
(fires on a new pending request, including a declined row revived).

The push payload is **metadata only** — `kind`, `from_user`, `dedup_key` —
because message content is sealed ciphertext the server cannot read.
`dedup_key` = SHA-256 of the decoded ciphertext, identical to the key the
app derives for the same message on its mesh and online receive paths, so a
push banner replaces (never duplicates) one raised by a local delivery.

Delivery style: Android tokens get a **data-only, high-priority** message —
the app's background isolate renders the banner and applies dedup. iOS
tokens get a visible alert (data-only pushes don't reliably reach a killed
iOS app).

Failure isolation: `push_notify()` swallows every error and pg_net is
fire-and-forget — a broken push setup can never fail `send_message`.
Dead tokens (uninstall, or the app deleting its token on logout) bounce as
UNREGISTERED and the Edge Function prunes them from `push_tokens`.

## Tables & RPCs (migration `20260713010000_push_notifications.sql`)

- `push_tokens(token pk, username, platform, updated_at)` — RLS on, no
  client policies; only the RPCs write and only the service role reads.
- `register_push_token(push_token, platform)` — upsert, rebinds a token to
  whichever account is logged in on that device.
- `unregister_push_token(push_token)` — scoped to the caller's own rows.

## Setup

1. Firebase service account: Firebase console → Project settings → Service
   accounts → Generate new private key. Set it (single line) as a function
   secret:

   ```sh
   supabase secrets set FCM_SERVICE_ACCOUNT="$(cat service-account.json | tr -d '\n')"
   supabase secrets set PUSH_NOTIFY_SECRET="$(openssl rand -hex 32)"
   ```

2. Tell the database where the function lives (SQL editor, once per
   environment — until these exist `push_notify()` is a silent no-op):

   ```sql
   select vault.create_secret(
     'https://<project-ref>.supabase.co/functions/v1/push-notify',
     'push_notify_url');
   select vault.create_secret('<same value as PUSH_NOTIFY_SECRET>',
     'push_notify_secret');
   ```

3. Deploy: `supabase db push` and
   `supabase functions deploy push-notify` (`verify_jwt` is off in
   `config.toml`; auth is the `x-push-secret` header).
