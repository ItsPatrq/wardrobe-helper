"""Selling: resale valuation and marketplace listings."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.ai import AIError
from wardrobe.catalogue import owned_items
from wardrobe.config import get_settings
from wardrobe.models import Item, ItemStatus, Listing, ListingBase, ListingStatus
from wardrobe.selling import ai_value, apply_valuation, draft_listing, heuristic_value
from wardrobe.shops import marketplaces
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/selling", tags=["selling"])

# What a listing's status means for the item it sells.
ITEM_STATUS = {
    ListingStatus.DRAFT: ItemStatus.OWNED,
    ListingStatus.POSTED: ItemStatus.LISTED,
    ListingStatus.SOLD: ItemStatus.SOLD,
    ListingStatus.WITHDRAWN: ItemStatus.OWNED,
}


@router.get("")
def overview(request: Request, session: SessionDep):
    items = owned_items(session)
    listings = session.exec(select(Listing).order_by(col(Listing.created_at).desc())).all()
    total = sum(i.estimated_value or heuristic_value(i) or 0 for i in items)
    return templates.TemplateResponse(
        request,
        "selling/overview.html",
        {"items": items, "listings": listings, "total": total, "heuristic": heuristic_value},
    )


@router.post("/items/{item_id}/value")
def value_item(session: SessionDep, item_id: int, back: Annotated[str, Form()] = "/selling"):
    item = get_or_404(session, Item, item_id)
    ai, error = ai_module.get_ai(), None
    if ai is None:
        value = heuristic_value(item)
        apply_valuation(item, value, "" if value else "Add a purchase price for an estimate.")
    else:
        try:
            valuation = ai_value(item, ai)
            apply_valuation(item, valuation.suggested_price, (
                f"{valuation.low:.0f}–{valuation.high:.0f} {get_settings().currency}. "
                f"{valuation.reasoning}"
            ))  # fmt: skip
        except AIError as exc:
            error = str(exc)
    session.commit()
    return redirect(back, error)


@router.get("/items/{item_id}/listing")
def new_listing(request: Request, session: SessionDep, item_id: int, platform: str = ""):
    item = get_or_404(session, Item, item_id)
    places = marketplaces()
    platform = platform or (places[0].name if places else "")
    error = ""
    try:
        draft = draft_listing(item, platform, ai_module.get_ai())
    except AIError as exc:
        draft, error = draft_listing(item, platform, None), str(exc)
    listing = Listing(item_id=item.id, platform=platform, **draft.model_dump())
    return templates.TemplateResponse(
        request,
        "selling/listing.html",
        {"listing": listing, "item": item, "marketplaces": places, "error": error},
    )


@router.post("/items/{item_id}/listing")
def create_listing(session: SessionDep, item_id: int, data: Annotated[ListingBase, Form()]):
    get_or_404(session, Item, item_id)
    listing = Listing(**data.model_dump(), item_id=item_id, currency=get_settings().currency)
    session.add(listing)
    session.commit()
    return redirect(f"/selling/listings/{listing.id}")


@router.get("/listings/{listing_id}")
def show_listing(request: Request, session: SessionDep, listing_id: int):
    listing = get_or_404(session, Listing, listing_id)
    sell_url = next((m.sell_url for m in marketplaces() if m.name == listing.platform), "")
    return templates.TemplateResponse(
        request,
        "selling/listing.html",
        {"listing": listing, "item": listing.item, "marketplaces": marketplaces(),
         "sell_url": sell_url},
    )  # fmt: skip


@router.post("/listings/{listing_id}")
def update_listing(
    session: SessionDep,
    listing_id: int,
    data: Annotated[ListingBase, Form()],
    status: Annotated[ListingStatus, Form()] = ListingStatus.DRAFT,
):
    listing = get_or_404(session, Listing, listing_id)
    listing.sqlmodel_update(data.model_dump())
    listing.status = status
    listing.item.status = ITEM_STATUS[status]
    session.commit()
    return redirect(f"/selling/listings/{listing_id}")


@router.post("/listings/{listing_id}/delete")
def delete_listing(session: SessionDep, listing_id: int):
    listing = get_or_404(session, Listing, listing_id)
    if listing.status == ListingStatus.POSTED:
        listing.item.status = ItemStatus.OWNED
    session.delete(listing)
    session.commit()
    return redirect("/selling")
