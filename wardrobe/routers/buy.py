"""The buy list: what to buy for every look, where, and for how much."""

from collections import Counter
from typing import Annotated
from urllib.parse import parse_qs, urlencode, urlparse

from fastapi import APIRouter, Form, Query, Request
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe import jobs, kinds, look, results
from wardrobe.bought import decide
from wardrobe.buying import (
    DECISION_FILTERS,
    GROUPS,
    best_offer,
    buy_rows,
    grouped,
    row_of,
    shown_in,
    summary,
    to_decide,
    total,
    unfound,
)
from wardrobe.config import get_settings
from wardrobe.matching import owned_like, similar_items
from wardrobe.models import WORKING, Category, Decision, Inspiration, InspirationPiece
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


PAGE_ROWS = 30


@router.get("")
def buy_list(
    request: Request,
    session: SessionDep,
    group: str = "",
    show: str = "open",
    size: bool = False,
    deal: bool = False,
    after: int | None = None,
    upto: int | None = None,
):
    """The buy list, ``PAGE_ROWS`` at a time: ``after`` (a piece id) asks for the next ones,
    ``upto`` for everything through that piece (coming back to where one was).

    The place is a piece rather than a number, because rows leave the list as they are
    decided on while the owner reads. What one wants is a shopping list instead: short,
    whole, and by shop.
    """
    rows = buy_rows(session)
    show = show if show in DECISION_FILTERS else "open"
    if show == "want":
        group = group if group in GROUPS else "shop"
        wanted = shown_in(rows, show, deal=deal)
        return templates.TemplateResponse(
            request,
            "buy/list.html",
            {
                "groups": grouped(wanted, group),
                "group": group,
                "show": show,
                "size": False,
                "deal": deal,
                "deals": len(shown_in(rows, show, deal=True)),
                "total": total,
                "summary": summary(rows, deal=deal),
                "alike": 0,
                "nothing": nothing_yet(session, rows),
            },
        )
    group = group if group in ("look", "category") else "look"
    in_order = [row for _, members in grouped(rows, group) for row in members]
    places = {row.piece.id: n for n, row in enumerate(in_order, 1)}
    left = shown_in(in_order[places.get(after, 0) :], show, size, deal)
    until = places.get(upto, 0)
    # Some rows more, so that the piece is not stuck at the bottom of the screen.
    count = max(PAGE_ROWS, sum(places[row.piece.id] <= until for row in left) + 10)
    context = {
        "groups": grouped(left[:count], group),
        "next_after": left[count - 1].piece.id if len(left) > count else None,
        "group": group,
        "show": show,
        "size": size,
        "deal": deal,
    }
    if after and from_htmx(request):
        return templates.TemplateResponse(request, "buy/_groups.html", context)
    return templates.TemplateResponse(
        request,
        "buy/list.html",
        context
        | {
            "summary": summary(rows, size, deal),
            "alike": sum(len(members) for _, members in kinds.by_kind(rows)),
            "deals": len(shown_in(rows, show, size, True)),
            "nothing": nothing_yet(session, rows),
        },
    )


def nothing_yet(session, rows) -> dict | None:
    """What to say before there was anything to decide on: no look, one still being
    searched, or none with an offer. None once there was."""
    if any(row.best or row.decision != Decision.NONE for row in rows):
        return None
    looks = select(Inspiration).order_by(col(Inspiration.id).desc())
    return {
        "working": session.exec(looks.where(col(Inspiration.status).in_(WORKING))).first(),
        "looks": session.exec(looks).first(),
    }


@router.get("/pieces/{piece_id}/row")
def buy_row(request: Request, session: SessionDep, piece_id: int, shopping: bool = False):
    """One row, fetched again after an offer of the piece was turned down or restored."""
    row = row_of(session, get_or_404(session, InspirationPiece, piece_id))
    template = "buy/_shop_row.html" if shopping else "buy/_row.html"
    return templates.TemplateResponse(request, template, {"row": row})


DECIDED = {
    Decision.WANT: "Wanted",
    Decision.BOUGHT: "Marked as bought",
    Decision.SKIP: "Skipped",
    Decision.NONE: "Back to undecided",
}


def decided_event(request: Request, session, piece: InspirationPiece, was: Decision):
    """Tell the page what changed: it updates in place and offers to undo."""
    base = piece.base
    text = DECIDED[base.decision]
    if was == Decision.WANT and base.decision == Decision.SKIP:
        text = "Taken off your list"
    detail = {
        "piece": base.id,
        "value": base.decision.value,
        "text": f"{text}: {base.name}",
        "undo": {"url": f"/buy/pieces/{base.id}/decision", "values": {"to": was.value or "none"}},
    }
    if base.decision == Decision.BOUGHT and not base.items:
        best = best_offer(base)
        source = f"product_id={best.id}" if best else f"piece_id={base.id}"
        detail["link"] = {"label": "Add to wardrobe", "href": f"/wardrobe/new?{source}"}
    page = urlparse(request.headers.get("hx-current-url", ""))
    if page.path == "/buy":
        asked = parse_qs(page.query)
        now = summary(buy_rows(session), "size" in asked, "deal" in asked)
        now["want_total"] = format_money(now["want_total"], get_settings().currency)
        detail["summary"] = now
    return event("decided", **detail)


def decision_of(value: str) -> Decision:
    """A decision as forms send it ("none" for undecided: empty fields get lost)."""
    return Decision(value) if value in list(Decision) else Decision.NONE


@router.post("/pieces/{piece_id}/decision")
def decide_piece(
    request: Request, session: SessionDep, piece_id: int, to: Annotated[str, Form()] = "none"
):
    """Want, bought, skip or undecided. Sending the same twice changes nothing."""
    piece = get_or_404(session, InspirationPiece, piece_id).base
    was = piece.decision
    decide(piece, decision_of(to))
    session.add(piece)
    session.commit()
    if from_htmx(request):
        return decided_event(request, session, piece, was)
    return redirect(back_to(request, "/buy"))


def news(session, rows) -> dict[int, str]:
    """What the last search found for each undecided piece, by piece id (good news only)."""
    last = results.last_results(session, [row.piece.id for row in rows])
    found = {
        row.piece.id: results.news_of(row.piece, last.get(row.piece.id))
        for row in rows
        if row.piece.id in last
    }
    return {piece_id: text for piece_id, text in found.items() if text}


@router.post("/decisions")
def decide_many(
    session: SessionDep,
    piece_ids: Annotated[list[int], Form(alias="piece_id", default_factory=list)],
    to: Annotated[str, Form()] = "none",
):
    """The same decision for several pieces ("Skip all 63 accessories"), and its undo."""
    query = select(InspirationPiece).where(col(InspirationPiece.id).in_(piece_ids))
    for piece in session.exec(query).all():
        decide(piece, decision_of(to))
        session.add(piece)
    session.commit()
    return redirect("/buy/decide")


@router.post("/pieces/{piece_id}/choose")
def choose_offer(
    request: Request, session: SessionDep, piece_id: int, product_id: Annotated[int, Form()]
):
    """Buy this offer rather than the one ranked best (picking that one undoes it)."""
    base = get_or_404(session, InspirationPiece, piece_id).base
    base.chosen_id = None
    best = best_offer(base)
    if best is None or best.id != product_id:
        base.chosen_id = product_id
    session.add(base)
    session.commit()
    if from_htmx(request):
        return event("chosen", piece=base.id)
    return redirect(back_to(request, "/buy"))


# ---- Decide mode: one piece per screen ----


def own_one(session, row):
    """An owned item much like the piece on screen."""
    return row and owned_like(row.piece, similar_items(session, [row.piece], limit=8)[0])


@router.get("/decide")
def decide_mode(
    request: Request,
    session: SessionDep,
    category: str = "",
    size: bool = False,
    max_price: Annotated[str, Query(alias="max")] = "",
    look_id: Annotated[int | None, Query(alias="look")] = None,
    deal: bool = False,
    found: bool = False,
    others: bool = False,
):
    rows = buy_rows(session)
    fresh = news(session, rows)
    only = set(fresh) if found else without_kind(rows) if others else None
    digits = max_price.strip()
    limit = float(digits) if digits.isdigit() else None
    queue = to_decide(rows, category, size, limit, look_id, deal, only)
    every = to_decide(rows, look=look_id)
    unsorted = to_decide(rows, "", size, limit, look_id, deal, only)
    counts = Counter(row.piece.category for row in unsorted)
    return templates.TemplateResponse(
        request,
        "buy/decide.html",
        {
            "queue": queue,
            "row": queue[0] if queue else None,
            "own": own_one(session, queue[0] if queue else None),
            "news": fresh.get(queue[0].piece.id) if queue else "",
            "found": found,
            "others": others,
            "found_count": len(to_decide(rows, only=set(fresh))),
            "every": len(every),
            "category_counts": [(c, counts[c]) for c in Category if counts[c] or c == category],
            "category": category,
            "size": size,
            "deal": deal,
            "nothing": nothing_yet(session, rows),
            "max_price": digits if limit is not None else "",
            "look": session.get(Inspiration, look_id) if look_id else None,
        },
    )


@router.get("/pieces/{piece_id}/card")
def decide_card(request: Request, session: SessionDep, piece_id: int):
    """One piece as decide mode shows it."""
    row = row_of(session, get_or_404(session, InspirationPiece, piece_id))
    context = {
        "row": row,
        "own": own_one(session, row),
        "news": news(session, [row]).get(row.piece.id),
    }
    return templates.TemplateResponse(request, "buy/_card.html", context)


# ---- Similar pieces: all belts of all looks on one screen ----


def numbers(text: str) -> list[int]:
    return [int(n) for n in text.split(",") if n.isdigit()]


def without_kind(rows) -> set[int]:
    """The pieces /buy/kinds does not show: there are too few of their kind."""
    alike = {row.piece.id for _, members in kinds.by_kind(rows) for row in members}
    return {row.piece.id for row in rows} - alike


@router.get("/kinds")
def compare_kinds(
    request: Request,
    session: SessionDep,
    kind: str = "",
    later: str = "",
    want: str = "",
    ids: str = "",
    was: str = "",
    picked: str = "",
    muted: bool = False,
):
    """The largest kind first; ``later`` names the ones put off. ``ids``, ``want`` and
    ``was``: the decisions just saved, to say so and to undo them; ``picked``: the pieces to
    tick, those wanted before an undo."""
    rows = buy_rows(session)
    groups = kinds.by_kind(rows)
    put_off = [name for name in later.split(",") if name]
    ahead = [group for group in groups if group[0] not in put_off]
    ahead.sort(key=lambda group: group[0] != kind)
    return templates.TemplateResponse(
        request,
        "buy/kinds.html",
        {
            "group": ahead[0] if ahead else None,
            "left": len(ahead) - 1,
            "later": put_off,
            "put_off": [name for name, _ in groups if name in put_off],
            "others": len(to_decide(rows, only=without_kind(rows))),
            "saved": numbers(ids),
            "want": numbers(want),
            "picked": numbers(picked),
            "was": was,
            "muted": muted,
        },
    )


@router.post("/kinds")
def decide_kind(
    session: SessionDep,
    kind: Annotated[str, Form()],
    shown: Annotated[list[int], Form(alias="shown", default_factory=list)],
    piece_ids: Annotated[list[int], Form(alias="piece_id", default_factory=list)],
    later: Annotated[str, Form()] = "",
    mute: Annotated[bool, Form()] = False,
):
    """Want the chosen pieces and skip the others that were on the page. A piece decided
    elsewhere in the meantime keeps its decision."""
    query = select(InspirationPiece).where(col(InspirationPiece.id).in_(shown))
    changed, wanted = [], []
    for piece in session.exec(query).all():
        if piece.decision != Decision.NONE:
            continue
        chosen = piece.id in piece_ids and not mute
        decide(piece, Decision.WANT if chosen else Decision.SKIP)
        if chosen:
            wanted.append(piece.id)
        changed.append(piece.id)
        session.add(piece)
    session.commit()
    if mute:
        kinds.mute(session, kind)
    saved = {"later": later, "was": kind}
    saved |= {"want": ",".join(map(str, wanted)), "ids": ",".join(map(str, changed))}
    return redirect("/buy/kinds?" + urlencode(saved | ({"muted": 1} if mute else {})))


@router.post("/kinds/undo")
def undo_kind(
    session: SessionDep,
    kind: Annotated[str, Form()],
    ids: Annotated[str, Form()] = "",
    muted: Annotated[str, Form()] = "",
    want: Annotated[str, Form()] = "",
    later: Annotated[str, Form()] = "",
):
    """Back to undecided, on the same page with the same pieces picked."""
    query = select(InspirationPiece).where(col(InspirationPiece.id).in_(numbers(ids)))
    for piece in session.exec(query).all():
        decide(piece, Decision.NONE)
        session.add(piece)
    session.commit()
    if muted:
        kinds.unmute(session, kind)
    return redirect("/buy/kinds?" + urlencode({"kind": kind, "picked": want, "later": later}))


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
