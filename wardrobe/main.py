"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from wardrobe.config import get_settings
from wardrobe.db import init_db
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
    app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")

    @app.get("/")
    def home(request: Request):
        return templates.TemplateResponse(request, "home.html")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
