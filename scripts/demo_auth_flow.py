"""Drive the account auth flow end-to-end against a running backend.

Signup → (read the verify link from the uvicorn console log) → verify → login
→ refresh, then re-login with fresh keypairs to show the directory row rebind
to a new device. Mirrors demo_ticket_to_token.py.

Usage: with the backend running and MESHLINK_EMAIL_BACKEND=console,
    python scripts/demo_auth_flow.py [--base-url http://127.0.0.1:8000] [--token TOKEN]

Because the verification link is emailed (logged to the console in dev), the
script pauses for you to paste the token unless you pass --token.
"""
import argparse
import json
import secrets
import urllib.error
import urllib.request


def call(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def keypair() -> dict:
    return {"curve25519_pub": secrets.token_hex(32),
            "ed25519_pub": secrets.token_hex(32)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--token", help="verification token (skip the pause)")
    args = parser.parse_args()
    base = args.base_url

    email = f"demo-{secrets.token_hex(4)}@meshlink.dev"
    username = f"demo{secrets.token_hex(3)}"
    password = "password123"
    device1 = keypair()

    status, res = call(base, "POST", "/auth/signup",
                       {"email": email, "username": username,
                        "password": password, **device1})
    print(f"signup            : {status} {res}")

    token = args.token
    if not token:
        print("\nCheck the uvicorn console for a line like:")
        print(f"  {base}/auth/verify-email?token=<TOKEN>")
        token = input("paste the verification token here: ").strip()

    status, res = call(base, "POST", "/auth/verify-email", {"token": token})
    print(f"verify-email      : {status} {res}")

    status, session = call(base, "POST", "/auth/login",
                           {"email": email, "password": password, **device1})
    print(f"login (device 1)  : {status} username={session.get('username')} "
          f"access_len={len(session.get('access_token', ''))}")

    status, refreshed = call(base, "POST", "/auth/refresh",
                             {"refresh_token": session["refresh_token"]})
    print(f"refresh           : {status} rotated={refreshed.get('refresh_token') != session['refresh_token']}")

    # Log in from a "new device" — fresh keypairs bind to the same account.
    device2 = keypair()
    status, _ = call(base, "POST", "/auth/login",
                     {"email": email, "password": password, **device2})
    status, row = call(base, "GET", f"/directory/{username}")
    rebound = row.get("ed25519_pub") == device2["ed25519_pub"]
    print(f"new-device login  : directory reflects new keys={rebound}")
    print("\nNOTE: in a real two-DB deployment, POST /admin/sync-from-master "
          "must run before the node's local /directory reflects the rebind.")
    print("OK — account auth flow works end-to-end" if rebound else "MISMATCH")


if __name__ == "__main__":
    main()
