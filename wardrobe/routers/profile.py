"""The owner's body measurements and sizes."""

import re
from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Form, Request

from wardrobe.kinds import unmute
from wardrobe.models import Gender
from wardrobe.profile import (
    MEASUREMENTS,
    PLAUSIBLE,
    PLAUSIBLE_OTHERWISE,
    SIZES,
    get_profile,
    owner_gender,
)
from wardrobe.web import SessionDep, redirect, sizes_known, starting, templates

router = APIRouter(prefix="/profile", tags=["profile"])


NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:cm|kg)?", re.I)


def measurement(field: str, text: str) -> float | None:
    """The number in "98", "96,5" or "98 cm"; ValueError for anything else."""
    if not text:
        return None
    match = NUMBER.fullmatch(text)
    low, high = PLAUSIBLE.get(field, PLAUSIBLE_OTHERWISE)
    if match is None or not low <= (value := float(match[1].replace(",", "."))) <= high:
        raise ValueError(text)
    return value


def profile_page(request: Request, profile, saved: bool = False, wrong: dict | None = None):
    """``wrong``: what was typed in the fields that are no plausible number, to correct it there."""
    return templates.TemplateResponse(
        request,
        "profile.html",
        {
            "profile": profile,
            "measurements": MEASUREMENTS,
            "sizes": SIZES,
            "saved": saved,
            "wrong": wrong or {},
            "muted_kinds": [kind for kind in profile.muted_kinds.split(",") if kind],
            "genders": [Gender.MEN, Gender.WOMEN, Gender.ANY],
        },
    )


@router.get("")
def show_profile(request: Request, session: SessionDep, saved: bool = False):
    return profile_page(request, get_profile(session), saved)


@router.post("/kinds/allow")
def allow_kind(session: SessionDep, kind: Annotated[str, Form()]):
    """Search this kind of piece in new looks again."""
    unmute(session, kind)
    return redirect("/profile#kinds")


@router.post("")
async def save_profile(request: Request, session: SessionDep):
    form = await request.form()
    first_steps = starting()
    profile = get_profile(session)
    wrong = {}
    for field, _, _ in MEASUREMENTS:
        typed = str(form.get(field, "")).strip()
        try:
            setattr(profile, field, measurement(field, typed))
        except ValueError:
            wrong[field] = typed
    for field, _, _ in SIZES:
        setattr(profile, field, str(form.get(field, "")).strip())
    with suppress(ValueError):  # keep the old value
        profile.shops_for = Gender(str(form.get("shops_for", "")))
    profile.fit_notes = str(form.get("fit_notes", "")).strip()
    profile.favourite_shops = str(form.get("favourite_shops", "")).strip()
    session.add(profile)
    session.commit()
    owner_gender.cache_clear()
    if wrong:
        return profile_page(request, profile, saved=True, wrong=wrong)
    if first_steps and sizes_known():
        return redirect("/?done=sizes")
    return redirect("/profile?saved=1")
