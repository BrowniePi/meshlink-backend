"""Seed the master directory DB with demo users, so the NOC "Fetch live user
DB" button has something to pull.

Usage:
    MASTER_DB_URL=postgresql://meshlink:meshlink@localhost:5433/meshlink_master \
        python scripts/seed_master_db.py [count]

MASTER_DB_URL may also be a SQLite path for serverless demos.
"""
import os
import secrets
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.directory.dbx import connect  # noqa: E402

NAMES = ["ada", "grace", "alan", "edsger", "barbara", "donald", "radia",
         "vint", "tim", "linus", "margaret", "katherine"]


def main() -> None:
    url = os.environ.get("MASTER_DB_URL")
    if not url:
        raise SystemExit("MASTER_DB_URL not set")
    count = int(sys.argv[1]) if len(sys.argv) > 1 else len(NAMES)
    now = int(time.time())
    with connect(url) as db:
        for name in NAMES[:count]:
            db.execute(
                "INSERT INTO users (username, curve25519_pub, ed25519_pub, created_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (username) DO NOTHING",
                (name, secrets.token_hex(32), secrets.token_hex(32), now),
            )
        db.commit()
        total = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    print(f"master directory seeded — {total} users at {url}")


if __name__ == "__main__":
    main()
