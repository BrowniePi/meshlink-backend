from fastapi import FastAPI


def create_app() -> FastAPI:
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

    return app


app = create_app()
