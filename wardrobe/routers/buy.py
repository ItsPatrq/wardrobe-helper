"""The buy list: what to buy for every look, where, and for how much."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe import jobs, look
from wardrobe.buying import DECISION_FILTERS, buy_rows, grouped, piece_by_id, total, unfound
from wardrobe.models import Decision, InspirationPiece
from wardrobe.routers.shopping import back_to
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/buy", tags=["buy"])


@router.get("")
def buy_list(
    request: Request,
    session: SessionDep,
    group: str = "look",
    show: str = "open",
    size: bool = False,
):
    rows = buy_rows(session)
    wanted = DECISION_FILTERS.get(show, DECISION_FILTERS["open"])
    shown = [row for row in rows if row.decision in wanted and row.offers]
    if size:
        shown = [row for row in shown if row.best and row.best.in_my_size]
    want = [row for row in rows if row.decision == Decision.WANT]
    return templates.TemplateResponse(
        request,
        "buy/list.html",
        {
            "groups": grouped(shown, group),
            "group": group,
            "show": show,
            "size": size,
            "shown": len(shown),
            "total_shown": total(shown),
            "want_count": len(want),
            "total_want": total(want),
            "counts": {
                name: sum(r.decision in kinds for r in rows)
                for name, kinds in DECISION_FILTERS.items()
            },
            "unfound_count": len(unfound(session)),
        },
    )


@router.post("/pieces/{piece_id}/decision")
def decide(
    request: Request, session: SessionDep, piece_id: int, decision: Annotated[Decision, Form()]
):
    """Put a piece on the buy list, mark it bought, skip it — or undo (same button)."""
    piece = piece_by_id(session, piece_id)
    if piece is None:
        get_or_404(session, InspirationPiece, piece_id)
    piece.decision = Decision.NONE if piece.decision == decision else decision
    if piece.decision == Decision.BOUGHT:
        for product in piece.products:
            product.tracked = False  # bought: stop checking prices
            session.add(product)
    session.add(piece)
    session.commit()
    return redirect(back_to(request, "/buy"))


@router.get("/unfound")
def unfound_pieces(request: Request, session: SessionDep):
    rows = unfound(session)
    return templates.TemplateResponse(
        request,
        "buy/unfound.html",
        {
            "groups": grouped(rows, "category"),
            "count": len(rows),
            "estimates": {
                mode: jobs.estimate(f"search ({mode})") for mode in ("quick", "thorough")
            },
        },
    )


@router.post("/unfound/search")
def search_unfound(
    session: SessionDep,
    piece_ids: Annotated[list[int], Form(alias="piece_id", default_factory=list)],
    mode: Annotated[str, Form()] = "thorough",
):
    """Search the chosen pieces one after another (a usage limit pauses the queue)."""
    if not ai_module.ai_enabled():
        return redirect("/buy/unfound", ai_module.NOT_CONFIGURED)
    pieces = list(
        session.exec(select(InspirationPiece).where(col(InspirationPiece.id).in_(piece_ids)))
    )
    if not pieces:
        return redirect("/buy/unfound", "Choose at least one piece")
    look.start_queue(pieces, "search", mode)
    return redirect("/searches")
