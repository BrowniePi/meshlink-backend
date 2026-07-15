-- On hosted Supabase, pgcrypto is pre-installed in the `extensions` schema,
-- so init's `create extension if not exists pgcrypto` is a no-op and
-- gen_random_bytes()/digest() are not visible from a `search_path = public`
-- function. send_message therefore failed with 42883 (undefined function),
-- which PostgREST surfaces as HTTP 404 — breaking every online DM. Widen the
-- search path for the two functions that use pgcrypto; `extensions` last, so
-- a public-schema install (local dev) still wins.

alter function public.send_message(text, text)
  set search_path = public, extensions;
alter function public.relay_messages_notify()
  set search_path = public, extensions;
