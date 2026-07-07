import logging

from fastapi import FastAPI

from .attestation.router import router as attestation_router
from .dashboard.router import router as dashboard_router
from .heartbeat.router import router as heartbeat_router
from .tickets.router import router as tickets_router


def create_app() -> FastAPI:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = FastAPI(
        title="meshlink-backend",
        description="MeshLink ticketing + attestation backend (Phase 5). "
        "Issues test tickets and Ed25519-signed JWT attestation tokens; "
        "ingests node heartbeats.",
        version="0.1.0",
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(tickets_router)
    app.include_router(attestation_router)
    app.include_router(heartbeat_router)
    app.include_router(dashboard_router)

    return app


app = create_app()
