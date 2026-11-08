"""Shared web helpers: Jinja templates and common dependencies."""

from pathlib import Path
from typing import Annotated

from fastapi import Depends
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from wardrobe.config import get_settings
from wardrobe.db import get_session
from wardrobe.models import Category, Condition, Formality, ItemStatus, Season
from wardrobe.storage import thumb_of

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(
    settings=get_settings,
    categories=list(Category),
    formalities=list(Formality),
    seasons=list(Season),
    conditions=list(Condition),
    statuses=list(ItemStatus),
)
templates.env.filters["thumb"] = thumb_of

SessionDep = Annotated[Session, Depends(get_session)]
