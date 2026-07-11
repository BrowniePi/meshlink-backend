"""Email + password accounts: signup, login, refresh, verification, reset.

FastAPI is the auth authority. Accounts live on the auth/master DB alongside
the public `users` row; only that row propagates to nodes via the existing
directory sync. The account (email + password) is the durable identity — each
device holds its own mesh keypairs, and logging in from a new device rebinds
the account's `users` row to that device's fresh keys.
"""
import logging
import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field

from ..config import get_settings
from ..directory import store as directory_store
from ..directory.router import PUBKEY_PATTERN, USERNAME_PATTERN
from ..email.sender import get_sender
from . import pages, security, store
from .deps import require_auth
from .store import DuplicateEmail

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


# --- request/response models ---------------------------------------------

class SignupRequest(BaseModel):
    email: EmailStr
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=128)
    curve25519_pub: str = Field(pattern=PUBKEY_PATTERN)
    ed25519_pub: str = Field(pattern=PUBKEY_PATTERN)


class SignupResponse(BaseModel):
    username: str
    email: str
    email_verified: bool = False


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    curve25519_pub: str = Field(pattern=PUBKEY_PATTERN)
    ed25519_pub: str = Field(pattern=PUBKEY_PATTERN)


class SessionResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_at: int
    username: str


class RefreshRequest(BaseModel):
    refresh_token: str


class RefreshResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_at: int


class TokenRequest(BaseModel):
    token: str


class EmailRequest(BaseModel):
    email: EmailStr


class ResetRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


# --- helpers -------------------------------------------------------------

def _issue_session(db, username: str) -> SessionResponse:
    access_token, exp = security.issue_access_token(username)
    raw_refresh, refresh_hash = security.new_opaque_token()
    store.put_refresh_token(db, refresh_hash, username,
                            int(time.time()) + get_settings().refresh_token_ttl_s)
    return SessionResponse(access_token=access_token, refresh_token=raw_refresh,
                           expires_at=exp, username=username)


def _send(send, email: str, link: str) -> None:
    """Deliver one email as a background task — i.e. after the response has
    gone out. The provider round trip must not sit inside the caller's request
    budget: the phone caps a direct backend attempt at 8s, and a slow send used
    to time it out on a signup the server had in fact completed. The caller
    already holds its 201/202, so a failure here can only be logged; the user
    recovers via resend."""
    try:
        send(email, link)
    except Exception:
        logger.exception("email to %s failed", email)


def _queue_verification(db, background: BackgroundTasks, username: str,
                        email: str) -> None:
    raw, token_hash = security.new_opaque_token()
    settings = get_settings()
    store.put_email_token(db, token_hash, username, "verify",
                          int(time.time()) + settings.verification_ttl_s)
    link = f"{settings.app_base_url}/auth/verify-email?token={raw}"
    background.add_task(_send, get_sender().send_verification_email, email, link)


# --- endpoints -----------------------------------------------------------

@router.post("/signup", status_code=201, response_model=SignupResponse)
def signup(req: SignupRequest, background: BackgroundTasks) -> SignupResponse:
    """Create the public users row + the private account, mint a verification
    token, and send the email (after the response — see [_send]). No session is
    returned — login is blocked until the email is verified."""
    with store.connect_auth() as db:
        try:
            directory_store.create_user(db, req.username,
                                        req.curve25519_pub.lower(),
                                        req.ed25519_pub.lower())
        except directory_store.DuplicateUsername:
            raise HTTPException(status_code=409, detail="username already taken")
        try:
            account = store.create_account(db, req.username, req.email,
                                           security.hash_password(req.password))
        except DuplicateEmail:
            directory_store.delete_user(db, req.username)
            raise HTTPException(status_code=409, detail="email already registered")
        _queue_verification(db, background, req.username, req.email)
    logger.info("account signup: username=%s", req.username)
    return SignupResponse(**account)


@router.post("/login", response_model=SessionResponse)
def login(req: LoginRequest) -> SessionResponse:
    """Verify credentials, rebind the account's users row to this device's
    keys, and issue an access + refresh token pair. Blocked (403) until the
    email is verified. Unknown email and bad password share one 401 message so
    accounts can't be enumerated."""
    with store.connect_auth() as db:
        account = store.get_account_by_email(db, req.email)
        if account is None or not security.verify_password(
                account["password_hash"], req.password):
            raise HTTPException(status_code=401, detail="invalid credentials")
        if not account["email_verified"]:
            raise HTTPException(status_code=403, detail="email not verified")
        store.rebind_keys(db, account["username"], req.curve25519_pub.lower(),
                          req.ed25519_pub.lower())
        session = _issue_session(db, account["username"])
    logger.info("account login: username=%s", account["username"])
    return session


@router.post("/refresh", response_model=RefreshResponse)
def refresh(req: RefreshRequest) -> RefreshResponse:
    """Rotate refresh tokens: the presented token is revoked and a new pair is
    issued. Replaying a rotated (or expired/revoked) token is a 401."""
    token_hash = security.hash_token(req.refresh_token)
    with store.connect_auth() as db:
        row = store.get_refresh_token(db, token_hash)
        if row is None or row["revoked"] or row["expires_at"] < int(time.time()):
            raise HTTPException(status_code=401, detail="invalid or expired refresh token")
        store.revoke_refresh_token(db, token_hash)
        session = _issue_session(db, row["username"])
    return RefreshResponse(access_token=session.access_token,
                           refresh_token=session.refresh_token,
                           expires_at=session.expires_at)


@router.post("/verify-email")
def verify_email(req: TokenRequest) -> dict:
    with store.connect_auth() as db:
        username = store.consume_email_token(db, security.hash_token(req.token), "verify")
        if username is None:
            raise HTTPException(status_code=400, detail="invalid or expired token")
        store.set_email_verified(db, username)
    logger.info("email verified: username=%s", username)
    return {"verified": True}


@router.get("/verify-email", include_in_schema=False)
def verify_email_link(token: str) -> HTMLResponse:
    """Browser-facing target for the emailed link. Same logic as the POST, but
    returns a small HTML page so a user clicking the link sees a result."""
    with store.connect_auth() as db:
        username = store.consume_email_token(db, security.hash_token(token), "verify")
        if username is None:
            return HTMLResponse(pages.verify_failure_page(), status_code=400)
        store.set_email_verified(db, username)
    logger.info("email verified (browser): username=%s", username)
    return HTMLResponse(pages.verify_success_page())


@router.post("/resend-verification", status_code=202)
def resend_verification(req: EmailRequest, background: BackgroundTasks) -> dict:
    """Always 202 regardless of whether the email exists or is already
    verified — no account enumeration."""
    with store.connect_auth() as db:
        account = store.get_account_by_email(db, req.email)
        if account is not None and not account["email_verified"]:
            _queue_verification(db, background, account["username"],
                                account["email"])
    return {"status": "accepted"}


@router.post("/request-password-reset", status_code=202)
def request_password_reset(req: EmailRequest, background: BackgroundTasks) -> dict:
    """Always 202 — no account enumeration."""
    with store.connect_auth() as db:
        account = store.get_account_by_email(db, req.email)
        if account is not None:
            raw, token_hash = security.new_opaque_token()
            settings = get_settings()
            store.put_email_token(db, token_hash, account["username"], "reset",
                                  int(time.time()) + settings.reset_ttl_s)
            link = f"{settings.app_base_url}/auth/reset-password?token={raw}"
            background.add_task(_send, get_sender().send_reset_email,
                                account["email"], link)
    return {"status": "accepted"}


@router.get("/reset-password", include_in_schema=False)
def reset_password_page() -> HTMLResponse:
    """Browser-facing target for the emailed reset link. Serves the form only;
    the token stays in the query string and is validated when the form POSTs
    to the JSON endpoint below."""
    return HTMLResponse(pages.reset_password_page())


@router.post("/reset-password")
def reset_password(req: ResetRequest) -> dict:
    """Consume a reset token, set the new password, and revoke every existing
    refresh token so other sessions are logged out."""
    with store.connect_auth() as db:
        username = store.consume_email_token(db, security.hash_token(req.token), "reset")
        if username is None:
            raise HTTPException(status_code=400, detail="invalid or expired token")
        store.update_password_hash(db, username, security.hash_password(req.new_password))
        store.revoke_all_refresh_tokens(db, username)
    logger.info("password reset: username=%s", username)
    return {"reset": True}


@router.get("/me")
def me(username: str = Depends(require_auth)) -> dict:
    with store.connect_auth() as db:
        account = store.get_account_by_username(db, username)
    if account is None:
        raise HTTPException(status_code=404, detail="account not found")
    return {"username": account["username"], "email": account["email"],
            "email_verified": account["email_verified"]}
