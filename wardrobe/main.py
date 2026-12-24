"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from wardrobe import look, pricing
from wardrobe.config import get_settings
from wardrobe.db import init_db
from wardrobe.routers import (
    buy,
    home,
    inspirations,
    lookbook,
    outfits,
    profile,
    searches,
    selling,
    shopping,
    stylist,
    wardrobe,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    look.resume()  # looks left unfinished by a previous run
    stop_checks = pricing.start_auto_checks(get_settings().price_check_hours)
    yield
    if stop_checks:
        stop_checks.set()


def create_app() -> FastAPI:
    settings = get_settings()
    settings.media_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Wardrobe Helper", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.include_router(home.router)
    app.include_router(wardrobe.router)
    app.include_router(inspirations.router)
    app.include_router(shopping.router)
    app.include_router(buy.router)
    app.include_router(outfits.router)
    app.include_router(lookbook.router)
    app.include_router(selling.router)
    app.include_router(stylist.router)
    app.include_router(profile.router)
    app.include_router(searches.router)
    app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")

    @app.middleware("http")
    async def fresh_pages(request, call_next):
        """Pages show decisions and prices: going back must not bring up an old copy."""
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app
