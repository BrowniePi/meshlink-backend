-- MeshLink on Supabase: schema, RLS, and RPCs replacing the FastAPI backend.
--
-- Design notes carried over from the retired hosted backend:
--   * public keys are lowercase hex TEXT (not BYTEA) — matches wire hex and
--     keeps psql/debug output readable;
--   * timestamps are INTEGER Unix seconds (not TIMESTAMPTZ) — matches the
--     mesh wire format and the Flutter app's parsing;
--   * friendships store ONE row per pair, lexicographic (user_a <= user_b),
--     share flags travel with their user when the pair is flipped;
--   * relay_messages / location_blobs hold sealed ciphertext only. Never add
--     a plaintext location column anywhere.
--
-- RPCs raise errors with PTxxx SQLSTATEs so PostgREST maps them to the same
-- HTTP status codes the FastAPI handlers returned (PT404 -> 404, etc.).

create extension if not exists pgcrypto;

-- --- profiles (replaces users + the username/keys half of accounts) --------
-- Email/password/verification now live in auth.users (GoTrue). The account is
-- the durable identity; device mesh keys are rebound on login (phones UPDATE
-- their own row).

create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  username text not null unique check (username ~ '^[a-z0-9_.-]{1,32}$'),
  curve25519_pub text not null check (curve25519_pub ~ '^[0-9a-f]{64}$'),
  ed25519_pub text not null check (ed25519_pub ~ '^[0-9a-f]{64}$'),
  created_at bigint not null default extract(epoch from now())::bigint
);

alter table public.profiles enable row level security;

-- Directory is public by design (usernames + public keys only).
create policy profiles_public_read on public.profiles
  for select using (true);

-- Login rebinds device keys onto the account's row; column grants below stop
-- username edits.
create policy profiles_own_update on public.profiles
  for update using (id = auth.uid()) with check (id = auth.uid());

-- Created by trigger when GoTrue inserts the auth user. Username and device
-- keys ride in signUp's metadata. A duplicate username aborts the signup
-- (client pre-checks via username_available()).
create function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  uname text := lower(coalesce(new.raw_user_meta_data ->> 'username', ''));
  curve_pub text := lower(coalesce(new.raw_user_meta_data ->> 'curve25519_pub', ''));
  ed_pub text := lower(coalesce(new.raw_user_meta_data ->> 'ed25519_pub', ''));
begin
  insert into public.profiles (id, username, curve25519_pub, ed25519_pub)
  values (new.id, uname, curve_pub, ed_pub);
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Maps the caller's JWT to their username; every policy and RPC pivots on it.
create function public.current_username() returns text
language sql stable security definer set search_path = public as $$
  select username from public.profiles where id = auth.uid();
$$;

create function public.username_available(name text) returns boolean
language sql stable security definer set search_path = public as $$
  select not exists (select 1 from public.profiles where username = lower(name));
$$;

-- Public directory view: profiles minus the auth uuid.
create view public.directory as
  select username, curve25519_pub, ed25519_pub, created_at
  from public.profiles;

-- --- friendship mirror ------------------------------------------------------
-- Phones remain the source of truth for consent; this is the recovery mirror.

create table public.friendships (
  user_a text not null,
  user_b text not null,
  state text not null check (state in ('requested', 'pending', 'friends', 'revoked')),
  a_shares_loc boolean not null default false,
  b_shares_loc boolean not null default false,
  updated_at bigint not null default extract(epoch from now())::bigint,
  primary key (user_a, user_b),
  check (user_a <= user_b)
);

alter table public.friendships enable row level security;

create policy friendships_participant_read on public.friendships
  for select using (
    current_username() in (user_a, user_b)
  );

-- --- online friend requests -------------------------------------------------

create table public.friend_requests (
  from_user text not null,
  to_user text not null,
  state text not null check (state in ('pending', 'accepted', 'declined')),
  created_at bigint not null,
  updated_at bigint not null,
  primary key (from_user, to_user)
);

alter table public.friend_requests enable row level security;

create policy friend_requests_participant_read on public.friend_requests
  for select using (
    current_username() in (from_user, to_user)
  );

-- --- E2EE message relay (store-and-forward, ack = delete) -------------------

create table public.relay_messages (
  id text primary key,
  from_user text not null,
  to_user text not null,
  ciphertext text not null check (length(ciphertext) between 1 and 16384),
  created_at bigint not null
);

create index relay_messages_inbox on public.relay_messages (to_user, created_at, id);

alter table public.relay_messages enable row level security;

create policy relay_messages_recipient_read on public.relay_messages
  for select using (to_user = current_username());

-- --- sealed location blobs (latest-only, replace-all on upload) -------------

create table public.location_blobs (
  owner_user text not null,
  friend_user text not null,
  ciphertext text not null check (length(ciphertext) between 1 and 16384),
  updated_at bigint not null,
  primary key (owner_user, friend_user)
);

alter table public.location_blobs enable row level security;
-- No client policies: reads/writes only via get_location / put_location_blobs.

-- --- tickets & attestation audit (Edge Functions only, service role) --------
-- Previously ephemeral SQLite on Render; durable here.

create table public.tickets (
  ticket_id text primary key,
  event_id text not null,
  buyer_pubkey text not null,
  issued_at bigint not null,
  expires_at bigint not null
);

alter table public.tickets enable row level security;

create table public.attestations (
  id bigint generated always as identity primary key,
  ticket_id text not null,
  event_id text not null,
  device_pubkey text not null,
  token text not null,
  token_bytes integer not null,
  issued_at bigint not null,
  expires_at bigint not null
);

alter table public.attestations enable row level security;

-- --- events catalogue (was the MESHLINK_EVENTS env var) ---------------------

create table public.events (
  event_id text primary key check (length(event_id) between 1 and 25),
  name text not null
);

alter table public.events enable row level security;

create policy events_public_read on public.events
  for select using (true);

-- --- node heartbeats (telemetry, write-only for clients) --------------------

create table public.heartbeats (
  id bigint generated always as identity primary key,
  node_id text not null,
  payload jsonb not null,
  received_at bigint not null default extract(epoch from now())::bigint
);

create index heartbeats_node_time on public.heartbeats (node_id, received_at desc);

alter table public.heartbeats enable row level security;

create policy heartbeats_insert on public.heartbeats
  for insert with check (true);

-- --- RPCs -------------------------------------------------------------------

-- POST /online/friend-requests. Idempotent while pending; revives a
-- declined/accepted row back to pending.
create function public.send_friend_request(to_username text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
  pair_state text;
  req_state text;
  req_created bigint;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  if to_username = me then
    raise exception 'cannot friend yourself' using errcode = 'PT400';
  end if;
  if not exists (select 1 from profiles where username = to_username) then
    raise exception 'unknown username' using errcode = 'PT404';
  end if;
  select state into pair_state from friendships
    where user_a = least(me, to_username) and user_b = greatest(me, to_username);
  if pair_state = 'friends' then
    raise exception 'already friends' using errcode = 'PT409';
  end if;
  select state, created_at into req_state, req_created from friend_requests
    where from_user = me and to_user = to_username;
  if req_state = 'pending' then
    return jsonb_build_object('from_user', me, 'to_user', to_username,
                              'state', 'pending', 'created_at', req_created);
  end if;
  insert into friend_requests (from_user, to_user, state, created_at, updated_at)
  values (me, to_username, 'pending', now_s, now_s)
  on conflict (from_user, to_user) do update
    set state = excluded.state, created_at = excluded.created_at,
        updated_at = excluded.updated_at;
  return jsonb_build_object('from_user', me, 'to_user', to_username,
                            'state', 'pending', 'created_at', now_s);
end;
$$;

-- GET /online/friend-requests (pending only, split incoming/outgoing).
create function public.get_friend_requests() returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  me text := current_username();
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  return jsonb_build_object(
    'incoming', coalesce((
      select jsonb_agg(jsonb_build_object('from_user', from_user,
                                          'created_at', created_at)
                       order by created_at)
      from friend_requests where to_user = me and state = 'pending'), '[]'::jsonb),
    'outgoing', coalesce((
      select jsonb_agg(jsonb_build_object('to_user', to_user,
                                          'created_at', created_at)
                       order by created_at)
      from friend_requests where from_user = me and state = 'pending'), '[]'::jsonb));
end;
$$;

-- POST /online/friend-requests/{from}/accept. Preserves share flags if the
-- pair had a prior friendship row (revoked pair re-friending).
create function public.accept_friend_request(from_username text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
  a text; b text;
  prior_a_shares boolean;
  prior_b_shares boolean;
  friend jsonb;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  update friend_requests set state = 'accepted', updated_at = now_s
    where from_user = from_username and to_user = me and state = 'pending';
  if not found then
    raise exception 'no pending request' using errcode = 'PT404';
  end if;
  a := least(from_username, me);
  b := greatest(from_username, me);
  select a_shares_loc, b_shares_loc into prior_a_shares, prior_b_shares
    from friendships where user_a = a and user_b = b;
  insert into friendships (user_a, user_b, state, a_shares_loc, b_shares_loc, updated_at)
  values (a, b, 'friends', coalesce(prior_a_shares, false),
          coalesce(prior_b_shares, false), now_s)
  on conflict (user_a, user_b) do update
    set state = excluded.state, a_shares_loc = excluded.a_shares_loc,
        b_shares_loc = excluded.b_shares_loc, updated_at = excluded.updated_at;
  select jsonb_build_object('username', username, 'curve25519_pub', curve25519_pub,
                            'ed25519_pub', ed25519_pub, 'created_at', created_at)
    into friend from profiles where username = from_username;
  return jsonb_build_object('friend', friend);
end;
$$;

-- POST /online/friend-requests/{from}/decline. Silent to third parties.
create function public.decline_friend_request(from_username text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  update friend_requests set state = 'declined', updated_at = now_s
    where from_user = from_username and to_user = me and state = 'pending';
  if not found then
    raise exception 'no pending request' using errcode = 'PT404';
  end if;
  return jsonb_build_object('declined', from_username);
end;
$$;

-- POST /online/messages. Server relays sealed envelopes between friends only.
create function public.send_message(to_username text, ciphertext text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
  msg_id text := encode(gen_random_bytes(16), 'hex');
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  if (select state from friendships
      where user_a = least(me, to_username)
        and user_b = greatest(me, to_username)) is distinct from 'friends' then
    raise exception 'not friends' using errcode = 'PT403';
  end if;
  insert into relay_messages (id, from_user, to_user, ciphertext, created_at)
  values (msg_id, me, to_username, send_message.ciphertext, now_s);
  return jsonb_build_object('id', msg_id, 'created_at', now_s);
end;
$$;

-- POST /online/messages/ack. Ack = hard delete, scoped to my inbox.
create function public.ack_messages(ids text[]) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  removed integer;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  if array_length(ids, 1) > 500 then
    raise exception 'too many ids' using errcode = 'PT400';
  end if;
  delete from relay_messages where id = any (ids) and to_user = me;
  get diagnostics removed = row_count;
  return jsonb_build_object('acked', removed);
end;
$$;

-- PUT /online/location. Replace-all: absence == not shared, so revoking a
-- friend is re-uploading without them; empty list revokes everyone.
create function public.put_location_blobs(blobs jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
  blob jsonb;
  stored integer := 0;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  if jsonb_array_length(blobs) > 500 then
    raise exception 'too many blobs' using errcode = 'PT400';
  end if;
  delete from location_blobs where owner_user = me;
  for blob in select * from jsonb_array_elements(blobs) loop
    if length(blob ->> 'ciphertext') not between 1 and 16384 then
      raise exception 'invalid ciphertext' using errcode = 'PT400';
    end if;
    insert into location_blobs (owner_user, friend_user, ciphertext, updated_at)
    values (me, blob ->> 'friend_username', blob ->> 'ciphertext', now_s);
    stored := stored + 1;
  end loop;
  return jsonb_build_object('stored', stored);
end;
$$;

-- GET /online/location/{owner}. Uniform 404 for unknown / not-sharing /
-- never-shared — deliberately indistinguishable, mirrors mesh behaviour.
create function public.get_location(owner_username text) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  me text := current_username();
  blob_ciphertext text;
  blob_updated_at bigint;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  select ciphertext, updated_at into blob_ciphertext, blob_updated_at
    from location_blobs
    where owner_user = owner_username and friend_user = me;
  if not found then
    raise exception 'location not available' using errcode = 'PT404';
  end if;
  return jsonb_build_object('ciphertext', blob_ciphertext, 'updated_at', blob_updated_at);
end;
$$;

-- POST /friendships (best-effort mirror of phone-authoritative state). The
-- caller must be one of the pair.
create function public.mirror_friendship(user_a text, user_b text, state text,
                                         a_shares_loc boolean default false,
                                         b_shares_loc boolean default false)
returns jsonb
language plpgsql security definer set search_path = public as $$
-- Parameter names user_a/user_b are the PostgREST API; the pragma keeps them
-- from shadowing the identically named columns in ON CONFLICT.
#variable_conflict use_column
declare
  me text := current_username();
  now_s bigint := extract(epoch from now())::bigint;
  ca text; cb text; ca_shares boolean; cb_shares boolean;
begin
  if me is null then
    raise exception 'unauthorized' using errcode = 'PT401';
  end if;
  if me not in (user_a, user_b) then
    raise exception 'not your friendship' using errcode = 'PT403';
  end if;
  if state not in ('requested', 'pending', 'friends', 'revoked') then
    raise exception 'invalid state' using errcode = 'PT400';
  end if;
  if not exists (select 1 from profiles where username = user_a)
     or not exists (select 1 from profiles where username = user_b) then
    raise exception 'unknown username' using errcode = 'PT404';
  end if;
  if user_a <= user_b then
    ca := user_a; cb := user_b; ca_shares := a_shares_loc; cb_shares := b_shares_loc;
  else
    ca := user_b; cb := user_a; ca_shares := b_shares_loc; cb_shares := a_shares_loc;
  end if;
  insert into friendships (user_a, user_b, state, a_shares_loc, b_shares_loc, updated_at)
  values (ca, cb, mirror_friendship.state, ca_shares, cb_shares, now_s)
  on conflict (user_a, user_b) do update
    set state = excluded.state, a_shares_loc = excluded.a_shares_loc,
        b_shares_loc = excluded.b_shares_loc, updated_at = excluded.updated_at;
  return jsonb_build_object('user_a', ca, 'user_b', cb, 'state', mirror_friendship.state,
                            'a_shares_loc', ca_shares, 'b_shares_loc', cb_shares,
                            'updated_at', now_s);
end;
$$;

-- --- grants -----------------------------------------------------------------
-- Supabase grants broadly to anon/authenticated by default; narrow to exactly
-- what RLS is meant to gate.

revoke all on all tables in schema public from anon, authenticated;
revoke all on all functions in schema public from anon, authenticated, public;

grant select on public.profiles to anon, authenticated;
grant update (curve25519_pub, ed25519_pub) on public.profiles to authenticated;
grant select on public.directory to anon, authenticated;
grant select on public.friendships to authenticated;
grant select on public.friend_requests to authenticated;
grant select on public.relay_messages to authenticated;
grant select on public.events to anon, authenticated;
grant insert on public.heartbeats to anon, authenticated;

grant execute on function public.username_available(text) to anon, authenticated;
grant execute on function public.current_username() to authenticated;
grant execute on function public.send_friend_request(text) to authenticated;
grant execute on function public.get_friend_requests() to authenticated;
grant execute on function public.accept_friend_request(text) to authenticated;
grant execute on function public.decline_friend_request(text) to authenticated;
grant execute on function public.send_message(text, text) to authenticated;
grant execute on function public.ack_messages(text[]) to authenticated;
grant execute on function public.put_location_blobs(jsonb) to authenticated;
grant execute on function public.get_location(text) to authenticated;
grant execute on function public.mirror_friendship(text, text, text, boolean, boolean) to authenticated;

-- --- realtime ----------------------------------------------------------------
-- Push stays an optimization (poll is the delivery contract). Postgres Changes
-- respects the select RLS policies above, so a client only sees its own rows.

alter publication supabase_realtime add table public.relay_messages;
alter publication supabase_realtime add table public.friend_requests;
