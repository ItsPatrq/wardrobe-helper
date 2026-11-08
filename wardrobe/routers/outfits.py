"""Outfits: combine owned items, preview them, get suggestions."""

from typing import Annotated, Literal

from fastapi import APIRouter, Form, Query, Request, Response
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.ai import AIError
from wardrobe.models import Formality, Inspiration, Item, Outfit, OutfitSource, Season
from wardrobe.outfits import ai_suggest, assess, from_inspiration, owned_items, preview_png, suggest
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/outfits", tags=["outfits"])

ItemIds = Annotated[list[int], Form(alias="item_id")]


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
def new_outfit(request: Request, session: SessionDep, item_id: Annotated[list[int], Query()] = []):  # noqa: B006
    return templates.TemplateResponse(
        request,
        "outfits/new.html",
        {"items": owned_items(session), "selected": set(item_id)},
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
    combos = suggest(owned_items(session), formality or None, season or None)
    return templates.TemplateResponse(
        request,
        "outfits/suggest.html",
        {"combos": combos, "formality": formality, "season": season, "ideas": None},
    )


@router.post("/suggest/ai")
def ai_suggestions(request: Request, session: SessionDep, wish: Annotated[str, Form()] = ""):
    ai = ai_module.get_ai()
    ideas, error = [], ""
    if ai is not None:
        try:
            ideas = [
                (items, name, why, assess(items))
                for items, name, why in ai_suggest(session, ai, wish)
            ]
        except AIError as exc:
            error = str(exc)
    return templates.TemplateResponse(
        request,
        "outfits/suggest.html",
        {"combos": [], "formality": "", "season": "", "ideas": ideas, "wish": wish, "error": error},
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
    outfit.times_worn += 1
    for item in outfit.items:
        item.wear()
    session.commit()
    return redirect(f"/outfits/{outfit_id}")


@router.post("/{outfit_id}/delete")
def delete_outfit(session: SessionDep, outfit_id: int):
    session.delete(get_or_404(session, Outfit, outfit_id))
    session.commit()
    return redirect("/outfits")
