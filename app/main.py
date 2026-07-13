import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .attestation.router import router as attestation_router
from .auth.router import router as auth_router
from .config import get_settings
from .dashboard.router import router as dashboard_router
from .directory import dbx
from .directory.router import router as directory_router
from .events.router import router as events_router
from .heartbeat.router import router as heartbeat_router
from .noc.router import router as noc_router
from .online.router import router as online_router
from .tickets.router import router as tickets_router

_NOC_PORTAL_HTML = Path(__file__).parent / "noc" / "portal.html"


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Pay the Postgres handshake + schema assertion at boot, not inside
    whichever request happens to arrive first — that one would otherwise blow
    the phone's 8s cap on a backend call all by itself."""
    settings = get_settings()
    for url in {settings.auth_db_url, settings.directory_db_url}:
        if url.startswith(("postgres://", "postgresql://")):
            dbx.warm(url)
    yield


def create_app() -> FastAPI:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = FastAPI(
        lifespan=_lifespan,
        title="meshlink-backend",
        description="MeshLink ticketing + attestation backend (Phase 5). "
        "Issues test tickets and Ed25519-signed JWT attestation tokens; "
        "ingests node heartbeats.",
        version="0.1.0",
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/noc", include_in_schema=False)
    def noc_portal() -> FileResponse:
        return FileResponse(_NOC_PORTAL_HTML)

    app.include_router(tickets_router)
    app.include_router(events_router)
    app.include_router(attestation_router)
    app.include_router(heartbeat_router)
    app.include_router(dashboard_router)
    app.include_router(noc_router)
    app.include_router(directory_router)
    app.include_router(auth_router)
    app.include_router(online_router)

    return app


app = create_app()
