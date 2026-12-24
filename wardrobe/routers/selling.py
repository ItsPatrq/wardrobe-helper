"""Selling: resale valuation and marketplace listings."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.catalogue import owned_items
from wardrobe.config import get_settings
from wardrobe.models import Item, Listing, ListingBase, ListingStatus
from wardrobe.selling import (
    ai_value,
    apply_valuation,
    draft_listing,
    resale_value,
)
from wardrobe.shops import marketplaces
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/selling", tags=["selling"])


@router.get("")
def overview(request: Request, session: SessionDep):
    items = sorted(owned_items(session), key=lambda i: -i.idle_days)  # unworn longest first
    values = [(item, *resale_value(item)) for item in items]
    listings = session.exec(
        select(Listing).options(selectinload(Listing.item)).order_by(col(Listing.created_at).desc())
    ).all()
    return templates.TemplateResponse(
        request,
        "selling/overview.html",
        {
            "items": values,
            "listings": listings,
            "total": sum(value or 0 for _, value, _ in values),
        },
    )


TypedListing = Annotated[ListingBase, Form()]


def listing_form(request: Request, item: Item, typed: ListingBase | None = None, error: str = ""):
    """A new listing: what was typed so far, or a plain draft to start from."""
    places = marketplaces()
    if typed is None:
        platform = places[0].name if places else ""
        typed = draft_listing(item, platform, None).model_copy(update={"platform": platform})
    value, estimated = resale_value(item)
    return templates.TemplateResponse(
        request,
        "selling/listing.html",
        {
            "listing": Listing(**typed.model_dump(), item_id=item.id),
            "item": item,
            "value": value,
            "estimated": estimated,
            "marketplaces": places,
            "error": error,
        },
    )


@router.get("/items/{item_id}/listing")
def new_listing(request: Request, session: SessionDep, item_id: int):
    return listing_form(request, get_or_404(session, Item, item_id))


@router.post("/items/{item_id}/value")
def value_item(request: Request, session: SessionDep, item_id: int, typed: TypedListing):
    """Look up what the item sells for, and ask that price; the text typed stays."""
    item = get_or_404(session, Item, item_id)
    valuation, error = ai_module.run_ai(lambda ai: ai_value(item, ai))
    if valuation:
        currency = get_settings().currency
        apply_valuation(item, valuation.suggested_price, (
            f"{valuation.low:.0f}–{valuation.high:.0f} {currency}. {valuation.reasoning}"
        ))  # fmt: skip
        session.commit()
        typed.price = valuation.suggested_price
    return listing_form(request, item, typed, error and f"Could not look up the price: {error}")


@router.post("/items/{item_id}/listing/draft")
def ai_draft(request: Request, session: SessionDep, item_id: int, typed: TypedListing):
    """Let the AI write the text; when it fails, what was typed stays."""
    item = get_or_404(session, Item, item_id)
    draft, error = ai_module.run_ai(lambda ai: draft_listing(item, typed.platform, ai))
    if draft:
        typed = draft.model_copy(update={"platform": typed.platform})
    return listing_form(request, item, typed, error and f"The AI did not write it: {error}")


@router.post("/items/{item_id}/listing")
def create_listing(session: SessionDep, item_id: int, data: TypedListing):
    get_or_404(session, Item, item_id)
    listing = Listing(**data.model_dump(), item_id=item_id, currency=get_settings().currency)
    session.add(listing)
    session.commit()
    return redirect(f"/selling/listings/{listing.id}")


@router.get("/listings/{listing_id}")
def show_listing(request: Request, session: SessionDep, listing_id: int, sold: bool = False):
    listing = get_or_404(session, Listing, listing_id)
    places = marketplaces()
    return templates.TemplateResponse(
        request,
        "selling/listing.html",
        {
            "listing": listing,
            "just_sold": sold and listing.status == ListingStatus.SOLD,
            "item": listing.item,
            "marketplaces": places,
            "sell_url": next((m.sell_url for m in places if m.name == listing.platform), ""),
        },
    )


@router.post("/listings/{listing_id}")
def update_listing(
    session: SessionDep,
    listing_id: int,
    data: TypedListing,
    status: Annotated[ListingStatus | None, Form()] = None,
):
    """Save the text; the "It is posted" / "It is sold" buttons also send a status."""
    listing = get_or_404(session, Listing, listing_id)
    listing.sqlmodel_update(data.model_dump())
    if status is not None:
        listing.set_status(status)
    session.commit()
    sold = "?sold=1" if status == ListingStatus.SOLD else ""
    return redirect(f"/selling/listings/{listing_id}{sold}")


@router.post("/listings/{listing_id}/status")
def change_status(session: SessionDep, listing_id: int, to: Annotated[ListingStatus, Form()]):
    """Only the status, not the text (the undo of "It is sold")."""
    get_or_404(session, Listing, listing_id).set_status(to)
    session.commit()
    return redirect(f"/selling/listings/{listing_id}")


@router.post("/listings/{listing_id}/delete")
def delete_listing(session: SessionDep, listing_id: int):
    listing = get_or_404(session, Listing, listing_id)
    if listing.status == ListingStatus.POSTED:
        listing.set_status(ListingStatus.WITHDRAWN)
    session.delete(listing)
    session.commit()
    return redirect("/selling")
