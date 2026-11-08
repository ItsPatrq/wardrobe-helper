"""Lookbook: photos of the owner wearing their outfits."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.ai import AIError
from wardrobe.catalogue import owned_items
from wardrobe.lookbook import feedback
from wardrobe.models import Item, LookPhoto, Outfit
from wardrobe.storage import delete_media, save_image
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/lookbook", tags=["lookbook"])


@router.get("")
def list_looks(request: Request, session: SessionDep):
    looks = session.exec(
        select(LookPhoto).options(selectinload(LookPhoto.items))
        .order_by(col(LookPhoto.taken_on).desc(), col(LookPhoto.id).desc())
    ).all()  # fmt: skip
    outfits = session.exec(select(Outfit).order_by(col(Outfit.created_at).desc())).all()
    return templates.TemplateResponse(
        request, "lookbook/list.html", {"looks": looks, "outfits": outfits, "today": date.today()}
    )


@router.post("")
def add_look(
    session: SessionDep,
    photo: Annotated[UploadFile, File()],
    taken_on: Annotated[date, Form()],
    outfit_id: Annotated[int | None, Form()] = None,
    notes: Annotated[str, Form()] = "",
):
    path = save_image(photo, "lookbook")
    if path is None:
        raise HTTPException(status_code=400, detail="A photo is required")
    look = LookPhoto(photo=path, taken_on=taken_on, notes=notes)
    if outfit_id and (outfit := session.get(Outfit, outfit_id)):
        look.outfit_id, look.items = outfit.id, list(outfit.items)
        outfit.wear()
    session.add(look)
    session.commit()
    return redirect(f"/lookbook/{look.id}")


@router.get("/{look_id}")
def show_look(request: Request, session: SessionDep, look_id: int, error: str = ""):
    look = get_or_404(session, LookPhoto, look_id)
    return templates.TemplateResponse(
        request,
        "lookbook/detail.html",
        {"look": look, "items": owned_items(session), "worn": {i.id for i in look.items},
         "error": error},
    )  # fmt: skip


@router.post("/{look_id}")
def update_look(
    session: SessionDep,
    look_id: int,
    item_ids: Annotated[list[int], Form(alias="item_id", default_factory=list)],
    notes: Annotated[str, Form()] = "",
    rating: Annotated[int | None, Form(ge=1, le=5)] = None,
):
    look = get_or_404(session, LookPhoto, look_id)
    look.items = list(session.exec(select(Item).where(col(Item.id).in_(item_ids))).all())
    look.notes, look.rating = notes, rating
    session.commit()
    return redirect(f"/lookbook/{look_id}")


@router.post("/{look_id}/feedback")
def ask_feedback(session: SessionDep, look_id: int):
    look = get_or_404(session, LookPhoto, look_id)
    ai = ai_module.get_ai()
    if ai is None:
        return redirect(f"/lookbook/{look_id}", "AI is not configured")
    try:
        look.ai_feedback = feedback(look, ai)
    except AIError as exc:
        return redirect(f"/lookbook/{look_id}", str(exc))
    session.commit()
    return redirect(f"/lookbook/{look_id}")


@router.post("/{look_id}/delete")
def delete_look(session: SessionDep, look_id: int):
    look = get_or_404(session, LookPhoto, look_id)
    photo = look.photo
    session.delete(look)
    session.commit()
    delete_media(photo)
    return redirect("/lookbook")
