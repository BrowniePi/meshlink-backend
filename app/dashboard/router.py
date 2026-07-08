"""Basic organiser dashboard (Phase 7): the heartbeat data the backend has
been logging since Phase 5, rendered as one server-side HTML page per
request. One card per node (latest heartbeat) with a table of that node's
phone-telemetry reports. Deliberately no map yet — that arrives with a later
iteration; this page is tables only.

No templates, no JS framework, no static assets: the page auto-refreshes via
a meta tag, so it works from any browser on the venue network with zero build
steps.
"""
import html
import time

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from ..heartbeat.router import latest_all

router = APIRouter(tags=["dashboard"])

_REFRESH_S = 10

# A node that hasn't beaten for 3 intervals (heartbeats are 60 s) is stale —
# same "3 missed" convention the node applies to phone reports.
_STALE_AFTER_S = 180

_STYLE = """
body { font-family: system-ui, sans-serif; margin: 2rem; background: #f6f7f9; color: #1c1e21; }
h1 { font-size: 1.4rem; }
.meta { color: #5f6368; font-size: 0.85rem; margin-bottom: 1.5rem; }
.node { background: #fff; border: 1px solid #dadce0; border-radius: 8px;
        padding: 1rem 1.25rem; margin-bottom: 1.25rem; }
.node h2 { font-size: 1.05rem; margin: 0 0 0.25rem; }
.node .facts { color: #5f6368; font-size: 0.9rem; margin-bottom: 0.75rem; }
.stale { color: #c5221f; font-weight: 600; }
table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
th, td { text-align: left; padding: 0.35rem 0.75rem 0.35rem 0; border-bottom: 1px solid #eee; }
th { color: #5f6368; font-weight: 600; }
td.na { color: #9aa0a6; }
.empty { color: #9aa0a6; font-style: italic; }
"""


def _fmt_age(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s ago"
    return f"{seconds // 3600}h {seconds % 3600 // 60}m ago"


def _fmt_uptime(seconds: int) -> str:
    hours, rem = divmod(seconds, 3600)
    return f"{hours}h {rem // 60}m"


def _cell(value, suffix: str = "") -> str:
    if value is None:
        return '<td class="na">—</td>'
    return f"<td>{html.escape(str(value))}{suffix}</td>"


def _report_row(report) -> str:
    if report.lat is not None and report.lon is not None:
        location = f"<td>{report.lat:.5f}, {report.lon:.5f}</td>"
    else:
        location = '<td class="na">not shared</td>'
    charging = {True: "⚡ charging", False: "on battery", None: None}[report.charging]
    return (
        "<tr>"
        f"<td>{html.escape(report.peer_id)}</td>"
        f"{location}"
        f"{_cell(report.battery, '%')}"
        f"{_cell(charging)}"
        f"<td>{html.escape(_fmt_age(report.age_s))}</td>"
        "</tr>"
    )


def _node_card(hb, now: int) -> str:
    beat_age = max(0, now - hb.received_at)
    freshness = (
        f'<span class="stale">last heartbeat {html.escape(_fmt_age(beat_age))} — stale</span>'
        if beat_age > _STALE_AFTER_S
        else f"last heartbeat {html.escape(_fmt_age(beat_age))}"
    )
    facts = (
        f"zone {hb.zone_id} · {hb.connected_phone_count} phone(s) connected · "
        f"{hb.batman_peer_count} backhaul peer(s) · up {_fmt_uptime(hb.uptime_s)} · "
        f"{freshness}"
    )
    reports = hb.phone_telemetry.reports if hb.phone_telemetry else []
    if reports:
        rows = "".join(_report_row(r) for r in reports)
        body = (
            "<table><thead><tr><th>Phone</th><th>Location</th><th>Battery</th>"
            "<th>Power</th><th>Reported</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )
    else:
        body = '<p class="empty">No phone telemetry reported yet.</p>'
    return (
        '<section class="node">'
        f"<h2>{html.escape(hb.node_id)}</h2>"
        f'<p class="facts">{facts}</p>'
        f"{body}"
        "</section>"
    )


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    now = int(time.time())
    heartbeats = latest_all()
    if heartbeats:
        cards = "".join(_node_card(hb, now) for hb in heartbeats)
    else:
        cards = '<p class="empty">No heartbeats received yet.</p>'
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="{_REFRESH_S}">
<title>MeshLink dashboard</title>
<style>{_STYLE}</style>
</head>
<body>
<h1>MeshLink — organiser dashboard</h1>
<p class="meta">Latest heartbeat per node, refreshed every {_REFRESH_S}s.
Phone locations and battery come from the node's 2-minute telemetry ping;
phones that decline location sharing appear without coordinates.</p>
{cards}
</body>
</html>"""
