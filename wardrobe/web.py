"""Shared web helpers: Jinja templates and common dependencies."""

import re
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

from fastapi import Depends, Form, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from sqlmodel import Session

from wardrobe.ai import NOT_CONFIGURED, ai_enabled
from wardrobe.config import get_settings
from wardrobe.db import get_session
from wardrobe.models import (
    Category,
    Condition,
    Formality,
    Gender,
    ItemStatus,
    ListingStatus,
    LookStatus,
    Match,
    Season,
)
from wardrobe.storage import thumb_of

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
STYLESHEET = Path(__file__).parent / "static" / "style.css"


def asset_version() -> int:
    """Changes whenever the stylesheet does, so browsers never keep an outdated copy."""
    return STYLESHEET.stat().st_mtime_ns


templates.env.globals.update(
    settings=get_settings,
    asset_version=asset_version,
    ai_enabled=ai_enabled,
    ai_not_configured=NOT_CONFIGURED,
    categories=list(Category),
    formalities=list(Formality),
    seasons=list(Season),
    conditions=list(Condition),
    statuses=list(ItemStatus),
    listing_statuses=list(ListingStatus),
    LookStatus=LookStatus,
    Match=Match,
    Gender=Gender,
)
templates.env.filters["thumb"] = thumb_of


def source_names() -> list[str]:
    """Shops every product search must cover (see wardrobe.shopping.required_sources)."""
    from wardrobe.shops import shops_for

    s = get_settings()
    return [shop.name for shop in shops_for(s.country, s.shops_file)]


def required_for(piece) -> list[str]:
    """Shops the piece's last search had to cover (fewer for a quick search)."""
    from wardrobe.shopping import MODES, THOROUGH, required_sources

    return [shop.name for shop in required_sources(MODES.get(piece.searched_with, THOROUGH))]


def missed_sources(piece) -> list[str]:
    """Required shops the piece's last product search did not report covering."""
    checked = {name.strip().lower() for name in piece.sources_checked.split(",") if name.strip()}
    return [name for name in required_for(piece) if name.lower() not in checked]


IMAGE_SEARCHES = [
    ("Google Images", "https://www.google.com/search?tbm=isch&q={query}"),
    ("Pinterest", "https://www.pinterest.com/search/pins/?q={query}"),
]


def manual_search(piece) -> dict:
    """Names to search by and search links for finding a piece by hand.

    Each link keeps ``{query}`` so the page can swap in the name the owner picks.
    """
    from wardrobe.shops import shops_for

    s = get_settings()
    terms = [t.strip() for t in piece.search_terms.split("|") if t.strip()]
    for extra in (piece.search_query_local, piece.search_query, piece.name):
        if extra and extra.casefold() not in {t.casefold() for t in terms}:
            terms.append(extra)
    shops = [(shop.name, shop.search_url) for shop in shops_for(s.country, s.shops_file)]
    return {"terms": terms, "shops": shops, "images": IMAGE_SEARCHES}


def plan_usage() -> list[dict]:
    """The subscription's 5-hour and weekly limits for the header: % used, reset time."""
    from wardrobe.limits import latest, reset_in

    now = latest()
    return [
        {"name": label, "percent": round(now[key] * 100), "resets": reset_in(key)}
        for key, label in (("five_hour", "5 h"), ("seven_day", "week"))
        if key in now
    ]


def active_searches() -> int:
    from wardrobe import jobs

    return sum(job.active for job in jobs.all_jobs())


def jobs_for(**links):
    from wardrobe import jobs

    return jobs.active_for(**links)


def usage_since(start: dict) -> dict:
    from wardrobe.limits import used_since

    return used_since(start)


templates.env.globals.update(
    source_names=source_names,
    required_for=required_for,
    missed_sources=missed_sources,
    plan_usage=plan_usage,
    manual_search=manual_search,
    active_searches=active_searches,
    jobs_for=jobs_for,
    usage_since=usage_since,
)


def link_items(text: str) -> Markup:
    """Escape text and turn "#12" item references into links to the wardrobe."""
    return Markup(re.sub(r"#(\d+)", r'<a href="/wardrobe/\1">#\1</a>', str(escape(text))))


templates.env.filters["link_items"] = link_items

SessionDep = Annotated[Session, Depends(get_session)]
# Checkbox lists of owned items ("item_id" repeated); empty when nothing is ticked.
ItemIds = Annotated[list[int], Form(alias="item_id", default_factory=list)]


def get_or_404[T](session: Session, model: type[T], object_id: int) -> T:
    obj = session.get(model, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return obj


def redirect(url: str, error: str | None = None) -> RedirectResponse:
    """303 redirect after a POST, optionally carrying a short error message to display.

    Only same-site paths are allowed, so form-supplied targets cannot leave the app.
    """
    if not url.startswith("/") or url[1:2] in ("/", "\\"):
        url = "/"
    if error:
        url = f"{url}?{urlencode({'error': error[:300]})}"
    return RedirectResponse(url, status_code=303)
