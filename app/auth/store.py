"""Account, email-token, and refresh-token storage on the auth/master DB.

Reuses the directory's dual-driver Dbx wrapper (SQLite dev/tests, Postgres
prod). These tables live only on the auth DB and never sync to nodes — only
the public `users` row does, through the existing directory sync. `?`
placeholders throughout (Dbx rewrites them for Postgres); booleans read back as
0/1 on SQLite and bool on Postgres, so callers coerce with bool().
"""
import time

from ..config import get_settings
from ..directory.dbx import Dbx, connect


class DuplicateEmail(Exception):
    pass


def connect_auth() -> Dbx:
    return connect(get_settings().auth_db_url)


def create_account(db: Dbx, username: str, email: str, password_hash: str,
                   created_at: int | None = None) -> dict:
    """Insert an accounts row (email_verified=False). Assumes the caller
    already created the matching users row. Raises DuplicateEmail if the email
    is taken."""
    if created_at is None:
        created_at = int(time.time())
    existing = db.execute(
        "SELECT username FROM accounts WHERE email = ?", (email,)
    ).fetchone()
    if existing:
        raise DuplicateEmail(email)
    db.execute(
        "INSERT INTO accounts (username, email, password_hash, email_verified,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (username, email, password_hash, False, created_at, created_at),
    )
    db.commit()
    return {"username": username, "email": email, "email_verified": False}


def _account_row(row) -> dict | None:
    if row is None:
        return None
    return {
        "username": row[0],
        "email": row[1],
        "password_hash": row[2],
        "email_verified": bool(row[3]),
        "created_at": row[4],
        "updated_at": row[5],
    }


def get_account_by_email(db: Dbx, email: str) -> dict | None:
    row = db.execute(
        "SELECT username, email, password_hash, email_verified, created_at,"
        " updated_at FROM accounts WHERE email = ?",
        (email,),
    ).fetchone()
    return _account_row(row)


def get_account_by_username(db: Dbx, username: str) -> dict | None:
    row = db.execute(
        "SELECT username, email, password_hash, email_verified, created_at,"
        " updated_at FROM accounts WHERE username = ?",
        (username,),
    ).fetchone()
    return _account_row(row)


def set_email_verified(db: Dbx, username: str) -> None:
    db.execute(
        "UPDATE accounts SET email_verified = ?, updated_at = ? WHERE username = ?",
        (True, int(time.time()), username),
    )
    db.commit()


def update_password_hash(db: Dbx, username: str, password_hash: str) -> None:
    db.execute(
        "UPDATE accounts SET password_hash = ?, updated_at = ? WHERE username = ?",
        (password_hash, int(time.time()), username),
    )
    db.commit()


def rebind_keys(db: Dbx, username: str, curve25519_pub: str, ed25519_pub: str) -> None:
    """Point the account's public users row at a new device's keypairs. Called
    on login from a new device — the account is the identity, the device keys
    are swapped underneath it and propagate to nodes on the next sync."""
    db.execute(
        "UPDATE users SET curve25519_pub = ?, ed25519_pub = ? WHERE username = ?",
        (curve25519_pub, ed25519_pub, username),
    )
    db.commit()


# --- email tokens (verify / reset) ---------------------------------------

def put_email_token(db: Dbx, token_hash: str, username: str, purpose: str,
                    expires_at: int) -> None:
    db.execute(
        "INSERT INTO email_tokens (token_hash, username, purpose, expires_at,"
        " created_at) VALUES (?, ?, ?, ?, ?)",
        (token_hash, username, purpose, expires_at, int(time.time())),
    )
    db.commit()


def consume_email_token(db: Dbx, token_hash: str, purpose: str) -> str | None:
    """Single-use: return the username for an unexpired token of this purpose
    and delete it, else None. Expired tokens are cleaned up as they're hit."""
    row = db.execute(
        "SELECT username, expires_at FROM email_tokens"
        " WHERE token_hash = ? AND purpose = ?",
        (token_hash, purpose),
    ).fetchone()
    if row is None:
        return None
    username, expires_at = row[0], row[1]
    db.execute("DELETE FROM email_tokens WHERE token_hash = ?", (token_hash,))
    db.commit()
    if expires_at < int(time.time()):
        return None
    return username


# --- refresh tokens ------------------------------------------------------

def put_refresh_token(db: Dbx, token_hash: str, username: str,
                      expires_at: int) -> None:
    db.execute(
        "INSERT INTO refresh_tokens (token_hash, username, expires_at,"
        " created_at, revoked) VALUES (?, ?, ?, ?, ?)",
        (token_hash, username, expires_at, int(time.time()), False),
    )
    db.commit()


def get_refresh_token(db: Dbx, token_hash: str) -> dict | None:
    row = db.execute(
        "SELECT token_hash, username, expires_at, revoked FROM refresh_tokens"
        " WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if row is None:
        return None
    return {"token_hash": row[0], "username": row[1], "expires_at": row[2],
            "revoked": bool(row[3])}


def revoke_refresh_token(db: Dbx, token_hash: str) -> None:
    db.execute(
        "UPDATE refresh_tokens SET revoked = ? WHERE token_hash = ?",
        (True, token_hash),
    )
    db.commit()


def revoke_all_refresh_tokens(db: Dbx, username: str) -> None:
    db.execute(
        "UPDATE refresh_tokens SET revoked = ? WHERE username = ?",
        (True, username),
    )
    db.commit()
