"""Dashboard: the state of the wardrobe at a glance."""

from fastapi import APIRouter, Request
from sqlalchemy import func
from sqlmodel import select

from wardrobe.catalogue import current_deals
from wardrobe.models import Inspiration, Item, ItemStatus, LookPhoto, Outfit
from wardrobe.web import SessionDep, templates

router = APIRouter(tags=["home"])


def top_deals(session, count: int = 4):
    """Real deals first, then other markdowns; raised "regular" prices are left out."""
    deals = [p for p in current_deals(session) if p.promo != "inflated"]
    return sorted(deals, key=lambda p: p.promo != "real")[:count]


@router.get("/")
def home(request: Request, session: SessionDep):
    def count(model, *where) -> int:
        return session.exec(select(func.count()).select_from(model).where(*where)).one()

    owned = Item.status == ItemStatus.OWNED
    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "item_count": count(Item, owned),
            "counts": {
                "outfits": count(Outfit),
                "inspirations": count(Inspiration),
                "lookbook": count(LookPhoto),
            },
            "deals": top_deals(session),
            "unworn": session.exec(select(Item).where(owned, Item.times_worn == 0).limit(8)).all(),
        },
    )
