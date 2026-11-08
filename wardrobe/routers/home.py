"""Dashboard: the state of the wardrobe at a glance."""

from fastapi import APIRouter, Request
from sqlalchemy import func
from sqlmodel import col, select

from wardrobe.catalogue import owned_items
from wardrobe.models import Inspiration, LookPhoto, Outfit, Product
from wardrobe.web import SessionDep, templates

router = APIRouter(tags=["home"])


@router.get("/")
def home(request: Request, session: SessionDep):
    def count(model) -> int:
        return session.exec(select(func.count()).select_from(model)).one()

    items = owned_items(session)
    deals = [
        p for p in session.exec(select(Product).where(col(Product.tracked))).all()
        if p.discount_percent
    ]  # fmt: skip
    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "item_count": len(items),
            "counts": {
                "outfits": count(Outfit),
                "inspirations": count(Inspiration),
                "lookbook": count(LookPhoto),
            },
            "deals": sorted(deals, key=lambda p: -p.discount_percent)[:4],
            "unworn": [i for i in items if not i.times_worn][:8],
        },
    )
