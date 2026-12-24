"""Wardrobe catalogue: clothes, shoes and accessories the owner has."""

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import col, or_, select

from wardrobe.bought import decide, mark_bought, photo_for, prefilled_item
from wardrobe.models import (
    Category,
    Decision,
    InspirationPiece,
    Item,
    ItemBase,
    ItemStatus,
    Product,
)
from wardrobe.storage import delete_media, save_image
from wardrobe.web import SessionDep, get_or_404, templates

router = APIRouter(prefix="/wardrobe", tags=["wardrobe"])

PhotoUpload = Annotated[UploadFile | None, File()]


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
        {"items": items, "q": q, "category": category, "status": status},
    )


def sources(session, piece_id: int | None, product_id: int | None):
    """The look piece and product an item is added from (either may be None)."""
    product = session.get(Product, product_id) if product_id else None
    piece_id = piece_id or (product.piece_id if product else None)
    return (session.get(InspirationPiece, piece_id) if piece_id else None), product


@router.get("/new")
def new_item(
    request: Request,
    session: SessionDep,
    piece_id: int | None = None,
    product_id: int | None = None,
):
    """Empty form, or pre-filled from a look's piece and/or a found product."""
    piece, product = sources(session, piece_id, product_id)
    return templates.TemplateResponse(
        request,
        "wardrobe/form.html",
        {"item": prefilled_item(piece, product), "piece": piece, "product": product},
    )


@router.post("")
def create_item(
    session: SessionDep,
    data: Annotated[ItemBase, Form()],
    photo: PhotoUpload = None,
    piece_id: Annotated[int | None, Form()] = None,
    product_id: Annotated[int | None, Form()] = None,
):
    piece, product = sources(session, piece_id, product_id)
    item = Item.model_validate(
        data,
        update={
            "photo": save_image(photo, "items") or photo_for(piece, product),
            "piece_id": piece and piece.id,
            "product_id": product and product.id,
        },
    )
    if piece is not None:  # it is owned now: off the buy list, no more price checks
        decide(piece, Decision.BOUGHT)
        session.add(piece)
    mark_bought(product)
    session.add(item)
    session.commit()
    return RedirectResponse(f"/wardrobe/{item.id}", status_code=303)


@router.get("/{item_id}")
def show_item(request: Request, session: SessionDep, item_id: int):
    return templates.TemplateResponse(
        request, "wardrobe/detail.html", {"item": get_or_404(session, Item, item_id)}
    )


@router.get("/{item_id}/edit")
def edit_item(request: Request, session: SessionDep, item_id: int):
    return templates.TemplateResponse(
        request, "wardrobe/form.html", {"item": get_or_404(session, Item, item_id)}
    )


@router.post("/{item_id}")
def update_item(
    session: SessionDep,
    item_id: int,
    data: Annotated[ItemBase, Form()],
    photo: PhotoUpload = None,
):
    item = get_or_404(session, Item, item_id)
    item.sqlmodel_update(data.model_dump())
    old_photo = None
    if new_photo := save_image(photo, "items"):
        old_photo, item.photo = item.photo, new_photo
    session.commit()
    delete_media(old_photo)
    return RedirectResponse(f"/wardrobe/{item_id}", status_code=303)


@router.post("/{item_id}/worn")
def mark_worn(session: SessionDep, item_id: int):
    item = get_or_404(session, Item, item_id)
    item.wear()
    session.commit()
    return RedirectResponse(f"/wardrobe/{item_id}", status_code=303)


@router.post("/{item_id}/delete")
def delete_item(session: SessionDep, item_id: int):
    item = get_or_404(session, Item, item_id)
    photo = item.photo
    session.delete(item)
    session.commit()
    delete_media(photo)
    return RedirectResponse("/wardrobe", status_code=303)
