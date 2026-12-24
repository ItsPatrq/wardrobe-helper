"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from wardrobe import look, pricing
from wardrobe.config import get_settings
from wardrobe.db import init_db
from wardrobe.routers import (
    buy,
    clothes,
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
from wardrobe.web import from_htmx, templates


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    look.resume()  # looks left unfinished by a previous run
    stop_checks = pricing.start_auto_checks(get_settings().price_check_hours)
    yield
    if stop_checks:
        stop_checks.set()


def wants_page(request: Request) -> bool:
    """Whether a person is looking (rather than a script or htmx)."""
    return "text/html" in request.headers.get("accept", "") and not from_htmx(request)


def error_page(request: Request, status: int, title: str, text: str):
    context = {"title": title, "text": text}
    return templates.TemplateResponse(request, "error.html", context, status_code=status)


def create_app() -> FastAPI:
    settings = get_settings()
    settings.media_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Wardrobe Helper", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.include_router(home.router)
    app.include_router(clothes.router)  # before "/wardrobe/{item_id}"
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

    @app.exception_handler(RequestValidationError)
    async def wrong_address(request: Request, exc: RequestValidationError):
        if wants_page(request):
            return error_page(
                request, 422, "That did not work", "The address or form is not right."
            )
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(HTTPException)
    async def not_there(request: Request, exc: HTTPException):
        if exc.status_code == 404 and wants_page(request):
            return error_page(request, 404, "Not here", "It was deleted, or the address is wrong.")
        return await http_exception_handler(request, exc)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app
