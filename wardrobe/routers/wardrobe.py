"""Wardrobe catalogue: clothes, shoes and accessories the owner has."""

from collections import Counter
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import col, func, select

from wardrobe.bought import decide, mark_bought, photo_for, prefilled_item
from wardrobe.catalogue import owned_items
from wardrobe.models import (
    WEAR_ORDER,
    Category,
    Decision,
    InspirationPiece,
    Item,
    ItemBase,
    ItemStatus,
    Listing,
    OutfitItem,
    Product,
)
from wardrobe.profile import get_profile, usual_size
from wardrobe.storage import NotAnImage, delete_media, save_image
from wardrobe.web import SessionDep, get_or_404, starting, templates

router = APIRouter(prefix="/wardrobe", tags=["wardrobe"])

PhotoUpload = Annotated[UploadFile | None, File()]


@router.get("")
def list_items(
    request: Request,
    session: SessionDep,
    q: str = "",
    category: Annotated[Category | Literal[""], Query()] = "",
    status: Annotated[ItemStatus | Literal[""], Query()] = ItemStatus.OWNED,
    added: str = "",
):
    """List items. An empty ``category``/``status`` (the "All"/"Any" option) means no filter."""
    query = select(Item).order_by(col(Item.name))
    if status:
        query = query.where(Item.status == status)
    words = q.casefold().split()
    found = [item for item in session.exec(query) if all(w in item.search_text for w in words)]
    items = [item for item in found if not category or item.category == category]
    return templates.TemplateResponse(
        request,
        "wardrobe/list.html",
        {
            "items": sorted(items, key=lambda i: WEAR_ORDER.index(i.category)),
            "counts": Counter(item.category for item in found),
            "every": len(found),
            "q": q,
            "category": category,
            "status": status,
            "added": [n for n in added.split(",") if n.isdigit()],  # said in a toast, with undo
        },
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
    added: int | None = None,
):
    """Empty form, or pre-filled from a look's piece and/or a found product. ``added``: the
    item just saved with "Save and add another"."""
    piece, product = sources(session, piece_id, product_id)
    profile = get_profile(session)
    item = prefilled_item(piece, product, profile)
    return templates.TemplateResponse(
        request,
        "wardrobe/form.html",
        {"item": item, "piece": piece, "product": product, "usual_sizes": usual_sizes(profile),
         "added": session.get(Item, added) if added else None},
    )  # fmt: skip


def usual_sizes(profile) -> dict[str, str]:
    """The size the form fills in when a category is chosen."""
    return {category.value: usual_size(profile, category) for category in Category}


def form_again(request: Request, item: Item, error: str, piece=None, product=None):
    """The form as it was filled in, with what is wrong with its photo."""
    return templates.TemplateResponse(
        request,
        "wardrobe/form.html",
        {"item": item, "piece": piece, "product": product, "photo_error": error, "usual_sizes": {}},
        status_code=400,
    )


@router.post("")
def create_item(
    request: Request,
    session: SessionDep,
    data: Annotated[ItemBase, Form()],
    photo: PhotoUpload = None,
    piece_id: Annotated[int | None, Form()] = None,
    product_id: Annotated[int | None, Form()] = None,
    another: Annotated[bool, Form()] = False,
):
    piece, product = sources(session, piece_id, product_id)
    try:
        uploaded = save_image(photo, "items")
    except NotAnImage as exc:
        return form_again(request, Item.model_validate(data), str(exc), piece, product)
    item = Item.model_validate(
        data,
        update={
            "photo": uploaded or photo_for(piece, product),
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
    if another:
        target = f"/wardrobe/new?added={item.id}"
    else:
        first_steps = product is None and starting() and len(owned_items(session)) <= 3
        target = "/?done=item" if first_steps else f"/wardrobe/{item.id}"
    return RedirectResponse(target, status_code=303)


@router.get("/{item_id}")
def show_item(request: Request, session: SessionDep, item_id: int):
    item = get_or_404(session, Item, item_id)
    outfits = session.exec(select(func.count()).where(OutfitItem.item_id == item_id)).one()
    listing = session.exec(
        select(Listing).where(Listing.item_id == item_id).order_by(col(Listing.id).desc())
    ).first()
    return templates.TemplateResponse(
        request, "wardrobe/detail.html", {"item": item, "outfits": outfits, "listing": listing}
    )


@router.get("/{item_id}/edit")
def edit_item(request: Request, session: SessionDep, item_id: int):
    return templates.TemplateResponse(
        request, "wardrobe/form.html", {"item": get_or_404(session, Item, item_id)}
    )


@router.post("/{item_id}")
def update_item(
    request: Request,
    session: SessionDep,
    item_id: int,
    data: Annotated[ItemBase, Form()],
    photo: PhotoUpload = None,
):
    item = get_or_404(session, Item, item_id)
    try:
        new_photo = save_image(photo, "items")
    except NotAnImage as exc:
        typed = Item.model_validate(data, update={"id": item_id, "photo": item.photo})
        return form_again(request, typed, str(exc))
    item.sqlmodel_update(data.model_dump())
    old_photo = None
    if new_photo:
        old_photo, item.photo = item.photo, new_photo
    session.commit()
    delete_media(old_photo)
    return RedirectResponse(f"/wardrobe/{item_id}", status_code=303)


@router.post("/{item_id}/worn")
def mark_worn(session: SessionDep, item_id: int, undo: Annotated[bool, Form()] = False):
    item = get_or_404(session, Item, item_id)
    if undo:
        item.uncount_today()
    else:
        item.count_wear()
    session.commit()
    return RedirectResponse(f"/wardrobe/{item_id}", status_code=303)


@router.post("/{item_id}/delete")
def delete_item(session: SessionDep, item_id: int):
    item = get_or_404(session, Item, item_id)
    photo = item.photo
    for piece in session.exec(
        select(InspirationPiece).where(InspirationPiece.owned_item_id == item_id)
    ):
        piece.owned_item_id = None
    session.delete(item)
    session.commit()
    delete_media(photo)
    return RedirectResponse("/wardrobe", status_code=303)
