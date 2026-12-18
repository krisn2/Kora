"""FastAPI application entrypoint with draining support and lifespan management."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from kora_shared.config import Settings, get_settings
from kora_storage.factory import create_storage_bundle
from kora_storage.protocols import StorageBundle

from kora_api.auth.routes import router as auth_router
from kora_api.routes.admin_routes import router as admin_router
from kora_api.routes.app_routes import router as app_router
from kora_api.routes.leads_ingest import router as leads_ingest_router
from kora_api.routes.voice_routes import router as voice_router
from kora_api.routes.ws import router as ws_router
from kora_api.seed_templates import seed_defaults

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    storage: StorageBundle | None = None,
) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        bundle = storage or create_storage_bundle(cfg)
        app.state.settings = cfg
        app.state.storage = bundle
        app.state.is_draining = False
        app.state.active_calls = 0
        await bundle.ensure_indexes()
        await seed_defaults(bundle, cfg)
        logger.info(
            "kora-api ready (backend=%s, mock=%s)", cfg.storage_backend, cfg.mock_providers
        )
        try:
            yield
        finally:
            app.state.is_draining = True
            await bundle.close()

    app = FastAPI(title="kora Voice AI API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "backend": cfg.storage_backend,
            "mock_providers": cfg.mock_providers,
            "active_calls": getattr(app.state, "active_calls", 0),
        }

    @app.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready")
    async def health_ready() -> JSONResponse:
        if getattr(app.state, "is_draining", False):
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "draining"},
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ready",
                "active_calls": getattr(app.state, "active_calls", 0),
                "mock_providers": cfg.mock_providers,
            },
        )

    @app.post("/internal/drain")
    async def begin_drain() -> dict[str, Any]:
        app.state.is_draining = True
        return {"draining": True, "active_calls": getattr(app.state, "active_calls", 0)}

    app.include_router(auth_router)
    app.include_router(app_router)
    app.include_router(voice_router)
    app.include_router(leads_ingest_router)
    app.include_router(admin_router)
    app.include_router(ws_router)

    web_dist = Path(__file__).resolve().parents[4] / "web" / "dist"
    if web_dist.is_dir():
        assets_dir = web_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="web-assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "health/", "internal/", "docs", "openapi.json")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = web_dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(web_dist / "index.html")

    return app


app = create_app()

