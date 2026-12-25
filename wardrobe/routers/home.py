"""Home: what to do next, most useful first."""

import time

from fastapi import APIRouter, Request
from sqlmodel import col, func, select

from wardrobe import jobs, results
from wardrobe.buying import UNDECIDED, BuyRow, buy_rows, summary, to_decide
from wardrobe.catalogue import owned_items
from wardrobe.clothes import JOB_KIND
from wardrobe.models import Decision, Inspiration, Item, ItemStatus, Product
from wardrobe.outfits import Suggestion, current_season, suggest, worn_today
from wardrobe.routers.buy import news
from wardrobe.web import SessionDep, templates

router = APIRouter(tags=["home"])
DAY = 24 * 3600


def deals_for_owner(rows: list[BuyRow]) -> list[Product]:
    """Best buys that are genuine deals, of pieces still wanted or undecided (wanted first)."""
    deals = [row for row in rows if row.deal and row.decision in UNDECIDED]
    return [row.best for row in sorted(deals, key=lambda row: row.decision != Decision.WANT)]


def first_idea(session) -> Suggestion | None:
    return next(iter(suggest(owned_items(session), None, current_season(), limit=1)), None)


@router.get("/")
def home(request: Request, session: SessionDep, done: str = "", added: str = ""):
    """``done``: the first step just finished, to say so and go on with the next one;
    ``added``: the items it added, to undo it."""
    owned = Item.status == ItemStatus.OWNED
    rows = buy_rows(session)
    wearing = worn_today(session)
    recent = [job for job in jobs.all_jobs() if job.active or time.time() - job.finished < DAY]
    searched = [job for job in recent if results.outcome(job)]
    fresh = news(session, rows)
    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "item_count": session.exec(select(func.count(col(Item.id))).where(owned)).one(),
            "done": done,
            "added": ",".join(n for n in added.split(",") if n.isdigit()),
            "summary": summary(rows),
            "waiting": [row for row in to_decide(rows) if row.piece.crop][:3],
            "running": [job for job in recent if job.active],
            "finished": next(
                (  # photos of clothes have their own line, "new items to check"
                    job
                    for job in recent
                    if not (job.active or job.cancelled or job.kind == JOB_KIND)
                ),
                None,
            ),
            "searched": len(searched),
            "search_summary": results.summary(searched),
            "found": len(to_decide(rows, only=set(fresh))),
            "wearing": wearing,
            "idea": None if wearing else first_idea(session),
            "deals": deals_for_owner(rows),
            "look_count": session.exec(select(func.count(col(Inspiration.id)))).one(),
        },
    )
