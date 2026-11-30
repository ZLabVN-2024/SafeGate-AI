import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from checkin.backend.routers import auth, events, gateway, manage

STATIC_DIR = Path(__file__).parent / "static"


def create_app() -> FastAPI:
    app = FastAPI(title="Checkin - Điểm danh cổng trường", version="0.1.0")
    app.include_router(auth.router)
    app.include_router(manage.router)
    app.include_router(events.router)
    app.include_router(gateway.router)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(STATIC_DIR / "index.html")

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
