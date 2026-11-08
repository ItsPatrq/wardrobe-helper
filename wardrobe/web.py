"""Shared web helpers: Jinja templates and common dependencies."""

from pathlib import Path
from typing import Annotated

from fastapi import Depends
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from wardrobe.config import get_settings
from wardrobe.db import get_session

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals["settings"] = get_settings

SessionDep = Annotated[Session, Depends(get_session)]
