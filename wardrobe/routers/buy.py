"""The buy list: what to buy for every look, where, and for how much."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe import jobs, look
from wardrobe.bought import decide
from wardrobe.buying import (
    DECISION_FILTERS,
    best_offer,
    buy_rows,
    grouped,
    row_of,
    shown_in,
    summary,
    unfound,
)
from wardrobe.config import get_settings
from wardrobe.models import Decision, InspirationPiece
from wardrobe.web import (
    SessionDep,
    back_to,
    event,
    format_money,
    from_htmx,
    get_or_404,
    redirect,
    templates,
)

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
    show = show if show in DECISION_FILTERS else "open"
    shown = shown_in(rows, show)
    if size:
        shown = [row for row in shown if row.best and row.best.in_my_size]
    if show == "want":  # what can be ordered right now comes first
        shown.sort(key=lambda row: not row.ready)
    return templates.TemplateResponse(
        request,
        "buy/list.html",
        {
            "groups": grouped(shown, group),
            "group": group,
            "show": show,
            "size": size,
            "summary": summary(rows),
        },
    )


@router.get("/pieces/{piece_id}/row")
def buy_row(request: Request, session: SessionDep, piece_id: int):
    """One row, fetched again after an offer of the piece was turned down or restored."""
    row = row_of(session, get_or_404(session, InspirationPiece, piece_id))
    return templates.TemplateResponse(request, "buy/_row.html", {"row": row})


DECIDED = {
    Decision.WANT: "On your buy list",
    Decision.BOUGHT: "Marked as bought",
    Decision.SKIP: "Skipped",
    Decision.NONE: "Back to undecided",
}


def decision_event(request: Request, session, piece: InspirationPiece, was: Decision):
    """Tell the page what changed: it updates in place and offers to undo."""
    base = piece.base
    detail = {
        "piece": base.id,
        "value": base.decision.value,
        "text": f"{DECIDED[base.decision]}: {base.name}",
        "undo": {"url": f"/buy/pieces/{base.id}/decision", "values": {"to": was.value or "none"}},
    }
    if base.decision == Decision.BOUGHT and not base.items:
        best = best_offer(base)
        source = f"product_id={best.id}" if best else f"piece_id={base.id}"
        detail["link"] = {"label": "Add to wardrobe", "href": f"/wardrobe/new?{source}"}
    if "/buy" in request.headers.get("hx-current-url", ""):
        now = summary(buy_rows(session))
        now["want_total"] = format_money(now["want_total"], get_settings().currency)
        detail["summary"] = now
    return event("decided", **detail)


@router.post("/pieces/{piece_id}/decision")
def decide_piece(
    request: Request,
    session: SessionDep,
    piece_id: int,
    decision: Annotated[Decision, Form()] = Decision.NONE,
    to: Annotated[str, Form()] = "",
):
    """Want, bought or skip a piece; the chosen one again takes it back. ``to`` sets a
    decision whatever it was before ("none" for undecided): that is what Undo sends."""
    piece = get_or_404(session, InspirationPiece, piece_id).base
    was = piece.decision
    if to:
        chosen = Decision(to) if to in list(Decision) else Decision.NONE
    else:
        chosen = Decision.NONE if was == decision else decision
    decide(piece, chosen)
    session.add(piece)
    session.commit()
    if from_htmx(request):
        return decision_event(request, session, piece, was)
    return redirect(back_to(request, "/buy"))


@router.get("/unfound")
def unfound_pieces(request: Request, session: SessionDep):
    rows = unfound(buy_rows(session))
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
