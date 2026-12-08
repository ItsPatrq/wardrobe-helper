"""The owner's body measurements and sizes."""

from contextlib import suppress

from fastapi import APIRouter, Request

from wardrobe.models import Gender
from wardrobe.profile import MEASUREMENTS, SIZES, get_profile, owner_gender
from wardrobe.web import SessionDep, redirect, templates

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("")
def show_profile(request: Request, session: SessionDep, saved: bool = False):
    return templates.TemplateResponse(
        request,
        "profile.html",
        {
            "profile": get_profile(session),
            "measurements": MEASUREMENTS,
            "sizes": SIZES,
            "saved": saved,
            "genders": [Gender.MEN, Gender.WOMEN, Gender.ANY],
        },
    )


@router.post("")
async def save_profile(request: Request, session: SessionDep):
    form = await request.form()
    profile = get_profile(session)
    for field, _, _ in MEASUREMENTS:
        raw = str(form.get(field, "")).replace(",", ".").strip()
        try:
            value = float(raw) if raw else None
        except ValueError:
            value = getattr(profile, field)  # keep the old value on a typo
        setattr(profile, field, value if value is None or value > 0 else None)
    for field, _, _ in SIZES:
        setattr(profile, field, str(form.get(field, "")).strip())
    with suppress(ValueError):  # keep the old value
        profile.shops_for = Gender(str(form.get("shops_for", "")))
    profile.fit_notes = str(form.get("fit_notes", "")).strip()
    profile.favourite_shops = str(form.get("favourite_shops", "")).strip()
    session.add(profile)
    session.commit()
    owner_gender.cache_clear()
    return redirect("/profile?saved=1")
