import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.contract import Module
from app.core.dashboard import router as dashboard_router
from app.db import init_db, make_engine
from app.registry import discover
from app.templating import build_templates

logging.basicConfig(level=logging.INFO)


def create_app(
    settings: Settings | None = None, modules: list[Module] | None = None
) -> FastAPI:
    """App factory. Run with: uvicorn app.main:create_app --factory"""
    settings = settings or Settings()
    modules = discover() if modules is None else modules
    engine = make_engine(settings.db_path)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        init_db(engine)
        yield

    app = FastAPI(title="Personal Dashboard", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.modules = modules
    app.state.templates = build_templates(modules)

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    app.mount(
        "/static",
        StaticFiles(directory=Path(__file__).parent / "static"),
        name="static",
    )
    app.include_router(dashboard_router)
    for m in modules:
        app.include_router(m.router, prefix=f"/m/{m.slug}")
    return app
