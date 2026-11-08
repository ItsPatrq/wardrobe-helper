"""Wardrobe catalogue: clothes, shoes and accessories the owner has."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import col, or_, select

from wardrobe.models import Category, Condition, Formality, Item, ItemBase, ItemStatus, Season
from wardrobe.storage import delete_media, save_image
from wardrobe.web import SessionDep, templates

router = APIRouter(prefix="/wardrobe", tags=["wardrobe"])

CHOICES = {
    "categories": list(Category),
    "formalities": list(Formality),
    "seasons": list(Season),
    "conditions": list(Condition),
    "statuses": list(ItemStatus),
}

PhotoUpload = Annotated[UploadFile | None, File()]


def get_item(session: SessionDep, item_id: int) -> Item:
    item = session.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.get("")
def list_items(
    request: Request,
    session: SessionDep,
    q: str = "",
    category: Annotated[Category | Literal[""], Query()] = "",
    status: Annotated[ItemStatus | Literal[""], Query()] = ItemStatus.OWNED,
):
    """List items. An empty ``category``/``status`` (the "All"/"Any" option) means no filter."""
    query = select(Item).order_by(col(Item.category), col(Item.name))
    if category:
        query = query.where(Item.category == category)
    if status:
        query = query.where(Item.status == status)
    if q:
        like = f"%{q}%"
        query = query.where(
            or_(
                *(
                    col(field).ilike(like)
                    for field in (Item.name, Item.brand, Item.color, Item.tags)
                )
            )
        )
    items = session.exec(query).all()
    return templates.TemplateResponse(
        request,
        "wardrobe/list.html",
        {"items": items, "q": q, "category": category, "status": status, **CHOICES},
    )


@router.get("/new")
def new_item(request: Request):
    return templates.TemplateResponse(request, "wardrobe/form.html", {"item": None, **CHOICES})


@router.post("")
def create_item(session: SessionDep, data: Annotated[ItemBase, Form()], photo: PhotoUpload = None):
    item = Item.model_validate(data, update={"photo": save_image(photo, "items")})
    session.add(item)
    session.commit()
    return RedirectResponse(f"/wardrobe/{item.id}", status_code=303)


@router.get("/{item_id}")
def show_item(request: Request, session: SessionDep, item_id: int):
    return templates.TemplateResponse(
        request, "wardrobe/detail.html", {"item": get_item(session, item_id)}
    )


@router.get("/{item_id}/edit")
def edit_item(request: Request, session: SessionDep, item_id: int):
    return templates.TemplateResponse(
        request, "wardrobe/form.html", {"item": get_item(session, item_id), **CHOICES}
    )


@router.post("/{item_id}")
def update_item(
    session: SessionDep,
    item_id: int,
    data: Annotated[ItemBase, Form()],
    photo: PhotoUpload = None,
):
    item = get_item(session, item_id)
    item.sqlmodel_update(data.model_dump())
    if new_photo := save_image(photo, "items"):
        delete_media(item.photo)
        item.photo = new_photo
    session.add(item)
    session.commit()
    return RedirectResponse(f"/wardrobe/{item_id}", status_code=303)


@router.post("/{item_id}/worn")
def mark_worn(session: SessionDep, item_id: int):
    item = get_item(session, item_id)
    item.times_worn += 1
    item.last_worn = date.today()
    session.add(item)
    session.commit()
    return RedirectResponse(f"/wardrobe/{item_id}", status_code=303)


@router.post("/{item_id}/delete")
def delete_item(session: SessionDep, item_id: int):
    item = get_item(session, item_id)
    delete_media(item.photo)
    session.delete(item)
    session.commit()
    return RedirectResponse("/wardrobe", status_code=303)
