"""NOC operator portal: the fleet view, the audit log, and the sync button.

Reads the local SQLite mirror in both modes rather than querying Supabase
directly. Heartbeats are written at the venue, so local is the authoritative
copy; tickets and attestations arrive through the sync worker's pull-down.
That makes the portal render identically with the uplink up or down, which is
the one property a NOC actually needs during an outage.

Guarded by a shared operator token (VENUE_NOC_TOKEN) — the audit log exposes
ticket and attestation records, so this must not be open on the venue LAN.
"""
import functools
import secrets
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import domain, heartbeat
from .config import get_settings
from .sync import UplinkDown

router = APIRouter(tags=["noc"])

_PORTAL = Path(__file__).with_name("noc_portal.html")
# Operators leave the portal open on a wall display for hours; the cookie
# outliving a shift avoids a mid-event re-auth.
_COOKIE = "noc_token"
_COOKIE_MAX_AGE = 60 * 60 * 24 * 7


class NocError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@functools.lru_cache
def _portal_html() -> str:
    return _PORTAL.read_text(encoding="utf-8")


def _presented_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return (request.headers.get("x-noc-token")
            or request.cookies.get(_COOKIE)
            or request.query_params.get("token")
            or "")


def require_operator(request: Request) -> None:
    configured = get_settings().noc_token
    if not configured:
        raise NocError(503, "NOC portal disabled: set VENUE_NOC_TOKEN")
    # compare_digest keeps the check constant-time; the token is a shared
    # secret an operator types, so it is worth not leaking its prefix.
    if not secrets.compare_digest(_presented_token(request), configured):
        raise NocError(401, "invalid or missing NOC operator token")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"code": f"PT{status}", "message": message,
                         "detail": message}, status_code=status)


@router.get("/noc", response_class=HTMLResponse)
def portal(request: Request) -> Response:
    try:
        require_operator(request)
    except NocError as exc:
        if exc.status == 401:
            # A browser navigating here cannot set a header — send it to the
            # token form rather than a bare 401 body.
            return HTMLResponse(_LOGIN_HTML, status_code=401)
        return _error(exc.status, exc.message)
    response = HTMLResponse(_portal_html())
    # Refresh the cookie so the ?token= link only has to be used once.
    response.set_cookie(_COOKIE, get_settings().noc_token, max_age=_COOKIE_MAX_AGE,
                        httponly=True, samesite="strict")
    return response


@router.get("/api/overview")
def overview(request: Request) -> Response:
    try:
        require_operator(request)
    except NocError as exc:
        return _error(exc.status, exc.message)
    db = request.app.state.db
    now = int(time.time())
    nodes = [heartbeat.node_view(node_id, payload, received_at, now)
             for node_id, payload, received_at in domain.latest_heartbeats(db)]
    zones = heartbeat.group_into_zones(nodes)
    return JSONResponse({
        "generated_at": now,
        "mode": "online" if request.app.state.worker.online else "offline",
        "totals": {
            "zones": len(zones),
            "nodes": len(nodes),
            "nodes_online": sum(1 for n in nodes if n["status"] == "online"),
            "phones": sum(n["connected_phone_count"] for n in nodes),
            "tickets_issued": domain.count_rows(db, "tickets"),
            "attestations_issued": domain.count_rows(db, "attestations"),
        },
        "zones": zones,
    })


@router.get("/api/db/{table}")
def db_table(table: str, request: Request) -> Response:
    try:
        require_operator(request)
    except NocError as exc:
        return _error(exc.status, exc.message)
    db = request.app.state.db
    if table == "tickets":
        rows = domain.list_tickets(db)
    elif table == "attestations":
        rows = domain.list_attestations(db)
    else:
        return _error(404, f"unknown table {table}")
    return JSONResponse({"rows": rows, "count": len(rows)})


@router.post("/admin/sync-from-master")
def sync_from_master(request: Request) -> Response:
    try:
        require_operator(request)
    except NocError as exc:
        return _error(exc.status, exc.message)
    try:
        return JSONResponse(request.app.state.worker.sync_profiles())
    except UplinkDown as exc:
        return _error(503, str(exc))
    except httpx.HTTPError as exc:
        return _error(502, f"master directory unreachable: {exc}")


_LOGIN_HTML = """<!doctype html>
<meta charset="utf-8">
<title>MeshLink NOC — operator token</title>
<style>
  body { background:#0b0d10; color:#e6e8eb; font:14px/1.6 system-ui, sans-serif;
         display:grid; place-items:center; height:100vh; margin:0; }
  form { display:flex; flex-direction:column; gap:12px; width:min(340px, 86vw); }
  h1 { font-size:15px; letter-spacing:.14em; text-transform:uppercase;
       color:#7c8894; margin:0 0 4px; }
  input, button { font:inherit; padding:10px 12px; border-radius:8px;
                  border:1px solid #263039; background:#12161b; color:inherit; }
  button { background:#1c2b3a; border-color:#2b4a66; cursor:pointer; }
</style>
<form method="get" action="/noc">
  <h1>MeshLink NOC</h1>
  <input name="token" type="password" placeholder="Operator token" autofocus>
  <button type="submit">Enter</button>
</form>
"""
