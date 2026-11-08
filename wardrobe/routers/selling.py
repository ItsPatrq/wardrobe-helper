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
    heuristic_value,
    resale_value,
)
from wardrobe.shops import marketplaces
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/selling", tags=["selling"])


@router.get("")
def overview(request: Request, session: SessionDep, error: str = ""):
    items = owned_items(session)
    listings = session.exec(
        select(Listing).options(selectinload(Listing.item)).order_by(col(Listing.created_at).desc())
    ).all()
    return templates.TemplateResponse(
        request,
        "selling/overview.html",
        {
            "items": [(item, *resale_value(item)) for item in items],
            "listings": listings,
            "total": sum(resale_value(item)[0] or 0 for item in items),
            "error": error,
        },
    )


@router.post("/items/{item_id}/value")
def value_item(session: SessionDep, item_id: int):
    item = get_or_404(session, Item, item_id)
    valuation, error = ai_module.run_ai(lambda ai: ai_value(item, ai))
    if valuation:
        currency = get_settings().currency
        apply_valuation(item, valuation.suggested_price, (
            f"{valuation.low:.0f}–{valuation.high:.0f} {currency}. {valuation.reasoning}"
        ))  # fmt: skip
    elif error == ai_module.NOT_CONFIGURED:
        value, error = heuristic_value(item), ""
        apply_valuation(item, value, "" if value else "Add a purchase price for an estimate.")
    session.commit()
    return redirect("/selling", error)


def listing_form(request: Request, item: Item, platform: str, use_ai: bool):
    """Render a new-listing form with a draft (AI only when explicitly asked)."""
    places = marketplaces()
    platform = platform or (places[0].name if places else "")
    draft, error = None, ""
    if use_ai:
        draft, error = ai_module.run_ai(lambda ai: draft_listing(item, platform, ai))
    draft = draft or draft_listing(item, platform, None)
    return templates.TemplateResponse(
        request,
        "selling/listing.html",
        {
            "listing": Listing(
                **draft.model_dump(exclude={"platform"}), item_id=item.id, platform=platform
            ),
            "item": item,
            "marketplaces": places,
            "error": error,
        },
    )


@router.get("/items/{item_id}/listing")
def new_listing(request: Request, session: SessionDep, item_id: int, platform: str = ""):
    return listing_form(request, get_or_404(session, Item, item_id), platform, use_ai=False)


@router.post("/items/{item_id}/listing/draft")
def ai_draft(
    request: Request, session: SessionDep, item_id: int, platform: Annotated[str, Form()] = ""
):
    return listing_form(request, get_or_404(session, Item, item_id), platform, use_ai=True)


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
    places = marketplaces()
    return templates.TemplateResponse(
        request,
        "selling/listing.html",
        {
            "listing": listing,
            "item": listing.item,
            "marketplaces": places,
            "sell_url": next((m.sell_url for m in places if m.name == listing.platform), ""),
        },
    )


@router.post("/listings/{listing_id}")
def update_listing(
    session: SessionDep,
    listing_id: int,
    data: Annotated[ListingBase, Form()],
    status: Annotated[ListingStatus, Form()] = ListingStatus.DRAFT,
):
    listing = get_or_404(session, Listing, listing_id)
    listing.sqlmodel_update(data.model_dump())
    listing.set_status(status)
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
