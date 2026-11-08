"""Outfits: combine owned items, preview them, get suggestions."""

from typing import Annotated, Literal

from fastapi import APIRouter, Form, Query, Request, Response
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.ai import AIError
from wardrobe.catalogue import owned_items
from wardrobe.models import Formality, Inspiration, Item, Outfit, OutfitSource, Season
from wardrobe.outfits import ai_suggest, assess, from_inspiration, preview_png, suggest
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/outfits", tags=["outfits"])

ItemIds = Annotated[list[int], Form(alias="item_id", default_factory=list)]


def png(data: bytes) -> Response:
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-cache"})


def items_by_ids(session: SessionDep, ids: list[int]) -> list[Item]:
    found = {i.id: i for i in session.exec(select(Item).where(col(Item.id).in_(ids))).all()}
    return [found[i] for i in dict.fromkeys(ids) if i in found]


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
):
    if not item_ids:
        return redirect("/outfits/new", "Pick at least one item")
    outfit = Outfit(
        name=name, occasion=occasion, notes=notes, source=source,
        items=items_by_ids(session, item_ids),
    )  # fmt: skip
    session.add(outfit)
    session.commit()
    return redirect(f"/outfits/{outfit.id}")


@router.get("/preview.png")
def preview_selection(session: SessionDep, item_id: Annotated[list[int], Query()] = []):  # noqa: B006
    return png(preview_png(items_by_ids(session, item_id)))


@router.get("/suggest")
def suggestions(
    request: Request,
    session: SessionDep,
    formality: Annotated[Formality | Literal[""], Query()] = "",
    season: Annotated[Season | Literal[""], Query()] = "",
):
    return templates.TemplateResponse(
        request,
        "outfits/suggest.html",
        {
            "mode": "rules",
            "suggestions": suggest(owned_items(session), formality or None, season or None),
            "formality": formality,
            "season": season,
        },
    )


@router.post("/suggest/ai")
def ai_suggestions(request: Request, session: SessionDep, wish: Annotated[str, Form()] = ""):
    suggestions, error = [], "AI is not configured (set WARDROBE_AI_PROVIDER)."
    try:
        if ai := ai_module.get_ai():
            suggestions, error = ai_suggest(session, ai, wish), ""
    except AIError as exc:
        error = str(exc)
    return templates.TemplateResponse(
        request,
        "outfits/suggest.html",
        {"mode": "ai", "suggestions": suggestions, "wish": wish, "error": error},
    )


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


@router.get("/{outfit_id}/preview.png")
def preview_outfit(session: SessionDep, outfit_id: int):
    return png(preview_png(get_or_404(session, Outfit, outfit_id).items))


@router.post("/{outfit_id}/rate")
def rate_outfit(session: SessionDep, outfit_id: int, rating: Annotated[int, Form(ge=1, le=5)]):
    get_or_404(session, Outfit, outfit_id).rating = rating
    session.commit()
    return redirect(f"/outfits/{outfit_id}")


@router.post("/{outfit_id}/worn")
def wear_outfit(session: SessionDep, outfit_id: int):
    outfit = get_or_404(session, Outfit, outfit_id)
    outfit.wear()
    session.commit()
    return redirect(f"/outfits/{outfit_id}")


@router.post("/{outfit_id}/delete")
def delete_outfit(session: SessionDep, outfit_id: int):
    session.delete(get_or_404(session, Outfit, outfit_id))
    session.commit()
    return redirect("/outfits")
