"""Lookbook: photos of the owner wearing their outfits."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.catalogue import items_by_ids, owned_items
from wardrobe.lookbook import feedback
from wardrobe.models import Item, LookPhoto, Outfit
from wardrobe.storage import NotAnImage, delete_media, save_image
from wardrobe.web import ItemIds, SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/lookbook", tags=["lookbook"])


@router.get("")
def list_looks(request: Request, session: SessionDep, error: str = ""):
    looks = session.exec(
        select(LookPhoto).options(selectinload(LookPhoto.items))
        .order_by(col(LookPhoto.taken_on).desc(), col(LookPhoto.id).desc())
    ).all()  # fmt: skip
    outfits = session.exec(select(Outfit).order_by(col(Outfit.created_at).desc())).all()
    return templates.TemplateResponse(
        request,
        "lookbook/list.html",
        {"looks": looks, "outfits": outfits, "today": date.today(), "error": error},
    )


@router.post("")
def add_look(
    session: SessionDep,
    photo: Annotated[UploadFile, File()],
    taken_on: Annotated[date, Form()],
    outfit_id: Annotated[int | None, Form()] = None,
    notes: Annotated[str, Form()] = "",
):
    try:
        path = save_image(photo, "lookbook")
    except NotAnImage as exc:
        return redirect("/lookbook", str(exc))
    if path is None:
        return redirect("/lookbook", "Choose a photo first")
    look = LookPhoto(photo=path, taken_on=taken_on, notes=notes)
    if outfit_id and (outfit := session.get(Outfit, outfit_id)):
        look.outfit_id, look.items = outfit.id, list(outfit.items)
        outfit.wear(taken_on)
    session.add(look)
    session.commit()
    return redirect(f"/lookbook/{look.id}")


def pickable(session: SessionDep, look: LookPhoto) -> list[Item]:
    """Owned items plus anything already tagged (even if since sold)."""
    owned = owned_items(session)
    return owned + [i for i in look.items if i not in owned]


@router.get("/{look_id}")
def show_look(
    request: Request, session: SessionDep, look_id: int, error: str = "", saved: bool = False
):
    look = get_or_404(session, LookPhoto, look_id)
    return templates.TemplateResponse(
        request,
        "lookbook/detail.html",
        {"look": look, "items": pickable(session, look), "worn": {i.id for i in look.items},
         "error": error, "saved": saved},
    )  # fmt: skip


def save_look(session, look_id: int, item_ids: list[int], notes: str, rating: int | None):
    look = get_or_404(session, LookPhoto, look_id)
    look.items = items_by_ids(session, item_ids)
    look.notes, look.rating = notes, rating
    session.commit()
    return look


@router.post("/{look_id}")
def update_look(
    session: SessionDep,
    look_id: int,
    item_ids: ItemIds,
    notes: Annotated[str, Form()] = "",
    rating: Annotated[int | None, Form(ge=1, le=5)] = None,
):
    save_look(session, look_id, item_ids, notes, rating)
    return redirect(f"/lookbook/{look_id}?saved=1")


@router.post("/{look_id}/feedback")
def ask_feedback(
    session: SessionDep,
    look_id: int,
    item_ids: ItemIds,
    notes: Annotated[str, Form()] = "",
    rating: Annotated[int | None, Form(ge=1, le=5)] = None,
):
    """Save what is on the page, then ask: the stylist should know the notes, and nothing
    typed may get lost."""
    look = save_look(session, look_id, item_ids, notes, rating)
    text, error = ai_module.run_ai(lambda ai: feedback(look, ai))
    if text:
        look.ai_feedback = text
        session.commit()
    return redirect(f"/lookbook/{look_id}", error)


@router.post("/{look_id}/delete")
def delete_look(session: SessionDep, look_id: int):
    look = get_or_404(session, LookPhoto, look_id)
    photo = look.photo
    session.delete(look)
    session.commit()
    delete_media(photo)
    return redirect("/lookbook")
