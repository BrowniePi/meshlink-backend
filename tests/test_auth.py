"""Email + password accounts: signup, verification, login, refresh, reset.

The email sender is patched to capture the verify/reset links (the raw token
only ever leaves the server through email, never the DB), so tests can follow
the link the way a user would.
"""
import secrets
import time

import pytest


@pytest.fixture()
def emails(monkeypatch):
    """Capture outbound emails as (purpose, to, link) tuples."""
    sent: list[tuple[str, str, str]] = []

    class Capture:
        def send_verification_email(self, to, link):
            sent.append(("verify", to, link))

        def send_reset_email(self, to, link):
            sent.append(("reset", to, link))

    monkeypatch.setattr("app.auth.router.get_sender", lambda: Capture())
    return sent


def make_body(email="ada@example.com", username="ada", password="password123"):
    return {
        "email": email,
        "username": username,
        "password": password,
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    }


def token_from(link: str) -> str:
    return link.split("token=")[1]


def signup_and_verify(client, emails, body):
    assert client.post("/auth/signup", json=body).status_code == 201
    token = token_from(emails[-1][2])
    assert client.post("/auth/verify-email", json={"token": token}).status_code == 200


# --- signup --------------------------------------------------------------

def test_signup_creates_account_and_sends_verification(client, emails):
    res = client.post("/auth/signup", json=make_body())
    assert res.status_code == 201
    data = res.json()
    assert data == {"username": "ada", "email": "ada@example.com",
                    "email_verified": False}
    assert emails and emails[0][0] == "verify" and emails[0][1] == "ada@example.com"
    # the public directory row exists immediately (no session, though)
    assert client.get("/directory/ada").status_code == 200


def test_signup_duplicate_username_409(client, emails):
    client.post("/auth/signup", json=make_body(email="a@x.com", username="ada"))
    res = client.post("/auth/signup", json=make_body(email="b@x.com", username="ada"))
    assert res.status_code == 409
    assert "username" in res.json()["detail"]


def test_signup_duplicate_email_409(client, emails):
    client.post("/auth/signup", json=make_body(email="dup@x.com", username="ada"))
    res = client.post("/auth/signup", json=make_body(email="dup@x.com", username="bob"))
    assert res.status_code == 409
    assert "email" in res.json()["detail"]


def test_signup_duplicate_email_frees_username(client, emails):
    """A signup rejected for a duplicate email must not squat the username —
    a later signup with the same username and a fresh email should succeed."""
    client.post("/auth/signup", json=make_body(email="dup@x.com", username="ada"))
    res = client.post("/auth/signup", json=make_body(email="dup@x.com", username="bob"))
    assert res.status_code == 409
    retry = client.post("/auth/signup", json=make_body(email="fresh@x.com", username="bob"))
    assert retry.status_code == 201


def test_signup_validation_422(client, emails):
    bad = make_body()
    bad["password"] = "short"  # < 8 chars
    assert client.post("/auth/signup", json=bad).status_code == 422
    bad = make_body()
    bad["email"] = "not-an-email"
    assert client.post("/auth/signup", json=bad).status_code == 422


# --- login gating + verification -----------------------------------------

def test_login_blocked_before_verification_403(client, emails):
    body = make_body()
    client.post("/auth/signup", json=body)
    res = client.post("/auth/login", json={
        "email": body["email"], "password": body["password"],
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    })
    assert res.status_code == 403
    assert res.json()["detail"] == "email not verified"


def test_verify_invalid_token_400(client, emails):
    assert client.post("/auth/verify-email",
                       json={"token": "nope"}).status_code == 400


def test_verify_expired_token_400(client, emails):
    from app.auth import security, store
    body = make_body()
    client.post("/auth/signup", json=body)
    raw, token_hash = security.new_opaque_token()
    with store.connect_auth() as db:
        store.put_email_token(db, token_hash, "ada", "verify", int(time.time()) - 1)
    res = client.post("/auth/verify-email", json={"token": raw})
    assert res.status_code == 400


def test_verify_link_get_returns_html(client, emails):
    body = make_body()
    client.post("/auth/signup", json=body)
    token = token_from(emails[-1][2])
    res = client.get(f"/auth/verify-email?token={token}")
    assert res.status_code == 200
    assert "verified" in res.text.lower()


def test_login_after_verification_returns_tokens(client, emails):
    body = make_body()
    signup_and_verify(client, emails, body)
    res = client.post("/auth/login", json={
        "email": body["email"], "password": body["password"],
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    })
    assert res.status_code == 200
    data = res.json()
    assert data["username"] == "ada"
    assert data["access_token"] and data["refresh_token"]
    assert data["expires_at"] > int(time.time())
    # the access token authenticates /auth/me
    me = client.get("/auth/me",
                    headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email_verified"] is True


# --- new-device rebind ---------------------------------------------------

def test_new_device_login_rebinds_directory_keys(client, emails):
    body = make_body()
    signup_and_verify(client, emails, body)
    original = client.get("/directory/ada").json()

    new_curve, new_ed = secrets.token_hex(32), secrets.token_hex(32)
    res = client.post("/auth/login", json={
        "email": body["email"], "password": body["password"],
        "curve25519_pub": new_curve, "ed25519_pub": new_ed,
    })
    assert res.status_code == 200
    rebound = client.get("/directory/ada").json()
    assert rebound["curve25519_pub"] == new_curve
    assert rebound["ed25519_pub"] == new_ed
    assert rebound["curve25519_pub"] != original["curve25519_pub"]


# --- refresh rotation ----------------------------------------------------

def test_refresh_rotates_and_rejects_reuse(client, emails):
    body = make_body()
    signup_and_verify(client, emails, body)
    session = client.post("/auth/login", json={
        "email": body["email"], "password": body["password"],
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    }).json()

    old_refresh = session["refresh_token"]
    res = client.post("/auth/refresh", json={"refresh_token": old_refresh})
    assert res.status_code == 200
    rotated = res.json()
    assert rotated["refresh_token"] != old_refresh

    # replaying the rotated (revoked) token fails
    assert client.post("/auth/refresh",
                       json={"refresh_token": old_refresh}).status_code == 401
    # the new one still works
    assert client.post("/auth/refresh",
                       json={"refresh_token": rotated["refresh_token"]}).status_code == 200


def test_refresh_invalid_token_401(client, emails):
    assert client.post("/auth/refresh",
                       json={"refresh_token": "bogus"}).status_code == 401


# --- password reset ------------------------------------------------------

def test_reset_password_revokes_refresh_tokens(client, emails):
    body = make_body()
    signup_and_verify(client, emails, body)
    session = client.post("/auth/login", json={
        "email": body["email"], "password": body["password"],
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    }).json()

    assert client.post("/auth/request-password-reset",
                       json={"email": body["email"]}).status_code == 202
    reset_link = emails[-1]
    assert reset_link[0] == "reset"
    reset_token = token_from(reset_link[2])

    res = client.post("/auth/reset-password",
                      json={"token": reset_token, "new_password": "newpassword456"})
    assert res.status_code == 200

    # old refresh tokens are dead
    assert client.post("/auth/refresh",
                       json={"refresh_token": session["refresh_token"]}).status_code == 401
    # old password no longer works; new one does
    def login(pw):
        return client.post("/auth/login", json={
            "email": body["email"], "password": pw,
            "curve25519_pub": secrets.token_hex(32),
            "ed25519_pub": secrets.token_hex(32),
        }).status_code
    assert login("password123") == 401
    assert login("newpassword456") == 200


def test_reset_link_get_returns_html_form(client):
    res = client.get("/auth/reset-password?token=whatever")
    assert res.status_code == 200
    assert "reset your password" in res.text.lower()


def test_request_reset_unknown_email_still_202(client, emails):
    assert client.post("/auth/request-password-reset",
                       json={"email": "nobody@x.com"}).status_code == 202
    assert emails == []


def test_resend_verification_always_202(client, emails):
    assert client.post("/auth/resend-verification",
                       json={"email": "nobody@x.com"}).status_code == 202


# --- no account enumeration ----------------------------------------------

def test_invalid_credentials_constant_message(client, emails):
    body = make_body()
    signup_and_verify(client, emails, body)
    login = lambda email, pw: client.post("/auth/login", json={
        "email": email, "password": pw,
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    })
    unknown = login("ghost@x.com", "password123")
    bad_pw = login(body["email"], "wrongpassword")
    assert unknown.status_code == bad_pw.status_code == 401
    assert unknown.json()["detail"] == bad_pw.json()["detail"] == "invalid credentials"
