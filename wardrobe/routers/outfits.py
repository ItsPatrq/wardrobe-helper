"""Outfits: combine owned items, wear them, get suggestions."""

from typing import Annotated, Literal

from fastapi import APIRouter, Form, Query, Request
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.catalogue import items_by_ids, owned_items
from wardrobe.models import Formality, Inspiration, Item, Outfit, OutfitSource, Season
from wardrobe.outfits import (
    ai_suggest,
    assess,
    current_season,
    from_inspiration,
    styles,
    suggest,
    worn_today,
)
from wardrobe.web import ItemIds, SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/outfits", tags=["outfits"])


@router.get("")
def list_outfits(request: Request, session: SessionDep):
    outfits = session.exec(
        select(Outfit).options(selectinload(Outfit.items)).order_by(col(Outfit.created_at).desc())
    ).all()
    return templates.TemplateResponse(request, "outfits/list.html", {"outfits": outfits})


@router.get("/new")
def new_outfit(
    request: Request,
    session: SessionDep,
    item_id: Annotated[list[int], Query()] = [],  # noqa: B006
    error: str = "",
):
    return templates.TemplateResponse(
        request,
        "outfits/new.html",
        {"items": owned_items(session), "selected": set(item_id), "error": error},
    )


@router.post("")
def create_outfit(
    session: SessionDep,
    item_ids: ItemIds,
    name: Annotated[str, Form()] = "",
    occasion: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    source: Annotated[OutfitSource, Form()] = OutfitSource.MANUAL,
    wear: Annotated[bool, Form()] = False,
):
    if not item_ids:
        return redirect("/outfits/new", "Pick at least one item")
    items = items_by_ids(session, item_ids)
    outfit = same_outfit(session, items) if wear else None
    if outfit is None:
        outfit = Outfit(name=name, occasion=occasion, notes=notes, source=source, items=items)
        session.add(outfit)
    if wear:
        outfit.wear()
    session.commit()
    return redirect(f"/outfits/{outfit.id}")


def same_outfit(session, items: list[Item]) -> Outfit | None:
    """The saved outfit of exactly these items: wearing it again must not save a copy."""
    ids = {item.id for item in items}
    saved = session.exec(select(Outfit).options(selectinload(Outfit.items))).all()
    return next((o for o in saved if {i.id for i in o.items} == ids), None)


IDEAS = 6


@router.get("/suggest")
def suggestions(
    request: Request,
    session: SessionDep,
    formality: Annotated[Formality | Literal[""], Query()] = "",
    season: Annotated[Season | None, Query()] = None,
    skip: Annotated[int, Query(ge=0)] = 0,
):
    """What to wear. The season is the current one unless chosen; "all" means any."""
    season = season or current_season()
    wanted = None if season == Season.ALL else season
    items = owned_items(session)
    wearing = worn_today(session)
    worn = wearing.items if wearing else ()
    ideas = suggest(items, formality or None, wanted, IDEAS, skip, worn)
    elsewhere = not ideas and bool(suggest(items, limit=1, worn=worn))
    return templates.TemplateResponse(
        request,
        "outfits/suggest.html",
        {"mode": "rules", "suggestions": ideas, "formality": formality, "season": season,
         "styles": styles(items, wanted), "wearing": wearing, "elsewhere": elsewhere,
         "skip": skip, "next_skip": skip + IDEAS if len(ideas) == IDEAS else 0},
    )  # fmt: skip


@router.post("/suggest/ai")
def ai_suggestions(request: Request, session: SessionDep, wish: Annotated[str, Form()] = ""):
    suggestions, error = ai_module.run_ai(lambda ai: ai_suggest(session, ai, wish))
    return templates.TemplateResponse(
        request,
        "outfits/suggest.html",
        {"mode": "ai", "suggestions": suggestions or [], "wish": wish, "error": error,
         "formality": "", "season": current_season()},
    )  # fmt: skip


@router.post("/from-inspiration/{inspiration_id}")
def recreate_inspiration(session: SessionDep, inspiration_id: int):
    outfit = from_inspiration(session, get_or_404(session, Inspiration, inspiration_id))
    return redirect(f"/outfits/{outfit.id}")


@router.get("/{outfit_id}")
def show_outfit(request: Request, session: SessionDep, outfit_id: int):
    outfit = get_or_404(session, Outfit, outfit_id)
    return templates.TemplateResponse(
        request, "outfits/detail.html", {"outfit": outfit, "verdict": assess(outfit.items)}
    )


@router.post("/{outfit_id}/rate")
def rate_outfit(session: SessionDep, outfit_id: int, rating: Annotated[int, Form(ge=1, le=5)]):
    get_or_404(session, Outfit, outfit_id).rating = rating
    session.commit()
    return redirect(f"/outfits/{outfit_id}")


@router.post("/{outfit_id}/worn")
def wear_outfit(session: SessionDep, outfit_id: int, undo: Annotated[bool, Form()] = False):
    outfit = get_or_404(session, Outfit, outfit_id)
    if undo:
        outfit.unwear()
    else:
        outfit.wear()
    session.commit()
    return redirect(f"/outfits/{outfit_id}")


@router.post("/{outfit_id}/delete")
def delete_outfit(session: SessionDep, outfit_id: int):
    session.delete(get_or_404(session, Outfit, outfit_id))
    session.commit()
    return redirect("/outfits")
