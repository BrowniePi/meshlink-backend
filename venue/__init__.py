"""Venue-local backend: a Supabase-shaped stand-in for offline venues.

Phones and nodes speak one protocol (Supabase REST). When the venue has
uplink this service is a transparent pass-through proxy to the real Supabase
project; when the uplink drops it keeps serving the store-and-forward subset
(friend requests, sealed DM relay, sealed location blobs, directory reads)
from SQLite, queueing every write in an outbox that is replayed to Supabase
once the uplink returns.

Auth stays with Supabase: access JWTs are verified offline against a cached
JWKS, so phones must have logged in online at least once. Signup/login/refresh
are impossible while offline — phones fall back to mesh-only when their token
expires, exactly as they do with no backend at all.
"""
