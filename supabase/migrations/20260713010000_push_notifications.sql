-- Push notifications for friend messaging.
--
-- Flow: send_message / send_friend_request insert a row → AFTER INSERT
-- trigger fires → push_notify() posts (via pg_net, async, fire-and-forget)
-- to the push-notify Edge Function → the function fans out FCM data
-- messages to the recipient's registered device tokens.
--
-- The push carries METADATA ONLY (kind, from_user, dedup_key) — message
-- content is E2EE and never leaves the phones in the clear. dedup_key is
-- the SHA-256 of the decoded ciphertext, the same key the app derives on
-- both the mesh and online receive paths, so a banner raised from the push
-- replaces (never duplicates) one raised from a local delivery.
--
-- Configuration lives in Vault so this migration ships no secrets:
--   select vault.create_secret('<edge function url>', 'push_notify_url');
--   select vault.create_secret('<shared secret>',     'push_notify_secret');
-- Until both exist, push_notify() is a silent no-op and messaging works
-- exactly as before. See docs/push-notifications.md.

create extension if not exists pg_net;

-- --- device push tokens ------------------------------------------------------

create table public.push_tokens (
  token text primary key check (length(token) between 1 and 4096),
  username text not null,
  platform text not null check (platform in ('android', 'ios')),
  updated_at bigint not null default extract(epoch from now())::bigint
);

create index push_tokens_user on public.push_tokens (username);

alter table public.push_tokens enable row level security;
-- No client policies: writes only via the RPCs below, reads only by the
-- service role (the Edge Function).

-- Upsert this device's FCM token onto the calling account. A token moving
-- between accounts (logout → other login on one phone) simply rebinds.
create function public.register_push_token(push_token text, platform text)
returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  if platform not in ('android', 'ios') then
    raise exception 'invalid platform' using errcode = 'PT400';
  end if;
  insert into push_tokens (token, username, platform, updated_at)
  values (push_token, me, register_push_token.platform, now_s)
  on conflict (token) do update
    set username = excluded.username, platform = excluded.platform,
        updated_at = excluded.updated_at;
  return jsonb_build_object('registered', true);
end;
$$;

create function public.unregister_push_token(push_token text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  delete from push_tokens where token = push_token and username = me;
  return jsonb_build_object('unregistered', true);
end;
$$;

revoke all on function public.register_push_token(text, text)
  from anon, authenticated, public;
revoke all on function public.unregister_push_token(text)
  from anon, authenticated, public;
grant execute on function public.register_push_token(text, text) to authenticated;
grant execute on function public.unregister_push_token(text) to authenticated;

-- --- outbound push (server → Edge Function → FCM) ---------------------------

-- Fire-and-forget notification of [to_username]'s devices. Never raises:
-- a broken push setup must not break message delivery.
create function public.push_notify(to_username text, from_username text,
                                   kind text, dedup_key text)
returns void
language plpgsql security definer set search_path = public as $$
declare
  fn_url text;
  fn_secret text;
begin
  select decrypted_secret into fn_url
    from vault.decrypted_secrets where name = 'push_notify_url';
  select decrypted_secret into fn_secret
    from vault.decrypted_secrets where name = 'push_notify_secret';
  if fn_url is null or fn_secret is null then
    return; -- push not configured; messaging works without it
  end if;
  perform net.http_post(
    url := fn_url,
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'x-push-secret', fn_secret
    ),
    body := jsonb_build_object(
      'to_user', to_username,
      'from_user', from_username,
      'kind', kind,
      'dedup_key', dedup_key
    )
  );
exception when others then
  null;
end;
$$;

create function public.relay_messages_notify() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  -- dedup_key = SHA-256 of the raw relay body — identical to what the app
  -- computes over the sealed payload it receives on either transport.
  perform push_notify(new.to_user, new.from_user, 'dm',
      encode(digest(decode(new.ciphertext, 'base64'), 'sha256'), 'hex'));
  return new;
end;
$$;

create trigger relay_messages_notify
  after insert on public.relay_messages
  for each row execute function public.relay_messages_notify();

create function public.friend_requests_notify() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  -- New request, or a declined/accepted row revived back to pending.
  if new.state = 'pending' and
     (tg_op = 'INSERT' or old.state is distinct from 'pending') then
    perform push_notify(new.to_user, new.from_user, 'friend_request', null);
  end if;
  return new;
end;
$$;

create trigger friend_requests_notify
  after insert or update on public.friend_requests
  for each row execute function public.friend_requests_notify();

-- Server-internal only: clients never call the notify plumbing directly.
revoke all on function public.push_notify(text, text, text, text)
  from anon, authenticated, public;
revoke all on function public.relay_messages_notify()
  from anon, authenticated, public;
revoke all on function public.friend_requests_notify()
  from anon, authenticated, public;
