import sqlite3


def seed_user(conn: sqlite3.Connection, username: str) -> None:
    conn.execute(
        "INSERT INTO profiles (username, curve25519_pub, ed25519_pub,"
        " created_at) VALUES (?, ?, ?, 1000)",
        (username, "aa" * 32, "bb" * 32),
    )
    conn.commit()
