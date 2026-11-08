"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from wardrobe.config import get_settings
from wardrobe.db import init_db
from wardrobe.routers import inspirations, lookbook, outfits, selling, shopping, wardrobe
from wardrobe.web import templates


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    settings.media_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Wardrobe Helper", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.include_router(wardrobe.router)
    app.include_router(inspirations.router)
    app.include_router(shopping.router)
    app.include_router(outfits.router)
    app.include_router(lookbook.router)
    app.include_router(selling.router)
    app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")

    @app.get("/")
    async def home(request: Request):
        return templates.TemplateResponse(request, "home.html")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app
