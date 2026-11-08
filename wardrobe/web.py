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
from wardrobe.models import Category, Condition, Formality, ItemStatus, ListingStatus, Season
from wardrobe.storage import thumb_of

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(
    settings=get_settings,
    ai_enabled=ai_enabled,
    ai_not_configured=NOT_CONFIGURED,
    categories=list(Category),
    formalities=list(Formality),
    seasons=list(Season),
    conditions=list(Condition),
    statuses=list(ItemStatus),
    listing_statuses=list(ListingStatus),
)
templates.env.filters["thumb"] = thumb_of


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
