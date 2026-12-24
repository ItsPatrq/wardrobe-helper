"""Home: what to do next, most useful first."""

import time

from fastapi import APIRouter, Request
from sqlmodel import col, func, select

from wardrobe import jobs
from wardrobe.buying import UNDECIDED, BuyRow, buy_rows, summary, to_decide
from wardrobe.catalogue import current_deals
from wardrobe.models import Decision, Item, ItemStatus, Product
from wardrobe.outfits import worn_today
from wardrobe.web import SessionDep, templates

router = APIRouter(tags=["home"])
DAY = 24 * 3600


def deals_for_owner(session, rows: list[BuyRow], count: int = 4) -> list[Product]:
    """Genuine deals the owner could order now, for pieces still wanted or undecided
    (wanted ones first)."""
    decisions = {row.piece.id: row.decision for row in rows}

    def decision(product: Product) -> Decision:
        return decisions.get(product.piece and product.piece.base.id, Decision.NONE)

    deals = [
        p
        for p in current_deals(session)
        if p.promo == "real"
        and p.buyable
        and (p.in_my_size or not p.size_matters)
        and decision(p) in UNDECIDED
    ]
    return sorted(deals, key=lambda p: decision(p) != Decision.WANT)[:count]


@router.get("/")
def home(request: Request, session: SessionDep):
    owned = Item.status == ItemStatus.OWNED
    rows = buy_rows(session)
    recent = [job for job in jobs.all_jobs() if job.active or time.time() - job.finished < DAY]
    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "item_count": session.exec(select(func.count(col(Item.id))).where(owned)).one(),
            "summary": summary(rows),
            "waiting": [row for row in to_decide(rows) if row.piece.crop][:3],
            "running": [job for job in recent if job.active],
            "finished": next((job for job in recent if not job.active and not job.cancelled), None),
            "wearing": worn_today(session),
            "deals": deals_for_owner(session, rows),
            "unworn": session.exec(select(Item).where(owned, Item.times_worn == 0).limit(8)).all(),
        },
    )
