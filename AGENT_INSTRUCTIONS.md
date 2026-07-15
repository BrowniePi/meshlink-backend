# MeshLink backend instructions

This repository has two active backend surfaces:

- `supabase/` is the authoritative online backend.
- `venue/` is the FastAPI + SQLite offline store-and-forward service reached
  through MeshLink nodes. Its outbox syncs mutations back to Supabase.

The former hosted FastAPI application under `app/` was retired and removed.
Do not recreate legacy `/online/*`, custom auth, Render, NOC, or dashboard
surfaces. New online behavior belongs in Supabase migrations/functions; new
offline behavior must preserve the Supabase-shaped contract in `venue/`.

Run `uv run pytest -q` after backend changes.
