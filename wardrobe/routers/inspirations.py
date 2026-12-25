"""Inspiration library: looks to recreate, broken down into pieces."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from wardrobe import jobs, look, results
from wardrobe.ai import ai_enabled
from wardrobe.bought import decide
from wardrobe.buying import best_offer
from wardrobe.claude_code import look_label, usage_by_label
from wardrobe.config import get_settings
from wardrobe.inspirations import add_inspiration
from wardrobe.kinds import muted_kinds
from wardrobe.matching import similar_items
from wardrobe.models import (
    THOROUGH,
    WORKING,
    Decision,
    Inspiration,
    InspirationPiece,
    Item,
    LookStatus,
    PieceBase,
    Product,
)
from wardrobe.storage import NotAnImage, delete_media, save_image
from wardrobe.url_import import AlreadyImported, URLImportError, import_from_url
from wardrobe.web import RELOAD, SessionDep, event, from_htmx, get_or_404, redirect, templates

router = APIRouter(prefix="/inspirations", tags=["inspirations"])


def detail_url(inspiration_id: int, error: str | None = None):
    return redirect(f"/inspirations/{inspiration_id}", error)


def list_url(error: str | None = None, **params: str):
    """The looks list; ``source`` shows only the looks imported from one post."""
    query = urlencode({k: v for k, v in params.items() if v})
    return redirect(f"/inspirations?{query}" if query else "/inspirations", error)


WITH_PRODUCTS = (
    selectinload(Inspiration.pieces)
    .selectinload(InspirationPiece.products)
    .selectinload(Product.history)
)


def start_looks(
    background: BackgroundTasks,
    session: Session,
    inspirations: list[Inspiration],
    reanalyse: bool = False,
    shop: bool = True,
    mode: str = "",
) -> None:
    """Run shop the look for these inspirations after the response is sent."""
    if ids := look.queue(session, inspirations):
        background.add_task(look.process, ids, reanalyse, shop, mode)


def start_new_looks(background: BackgroundTasks, session: Session, inspirations: list[Inspiration]):
    """Automatic run after an upload/import: shopping follows ``WARDROBE_AUTO_SHOP``."""
    start_looks(background, session, inspirations, shop=get_settings().auto_shop)


def look_text(inspiration: Inspiration) -> str:
    """Everything a look can be found by: its own words and its pieces'."""
    i = inspiration
    pieces = [f"{p.name} {p.color} {p.brand_guess} {p.category.value}" for p in i.pieces]
    return " ".join([i.title, i.style_tags, i.summary, i.notes, i.source, *pieces]).casefold()


LOOK_FILTERS = {
    "deal": lambda i: any(p.promo == "real" for piece in i.pieces for p in piece.offers()),
    "missing": lambda i: any(piece.searched and not piece.offers() for piece in i.pieces),
    "unsearched": lambda i: i.unsearched > 0,
    "shallow": lambda i: bool(i.to_deepen),
    "unanalysed": lambda i: not i.pieces,
    "working": lambda i: i.is_working or i.status == LookStatus.FAILED,
}  # fmt: skip


@router.get("")
def list_inspirations(
    request: Request,
    session: SessionDep,
    error: str = "",
    source: str = "",
    show: str = "",
    sort: str = "newest",
    q: str = "",
    url: str = "",
    known: bool = False,
):
    query = (
        select(Inspiration)
        .options(WITH_PRODUCTS)
        .order_by(col(Inspiration.created_at).desc(), col(Inspiration.id).desc())
    )
    if source:
        query = query.where(Inspiration.source == source)
    every = list(session.exec(query).all())
    words = q.casefold().split()
    if words:
        every = [i for i in every if all(word in look_text(i) for word in words)]
    totals = {i.id: look.look_total(i) for i in every}
    counts = {name: sum(1 for i in every if test(i)) for name, test in LOOK_FILTERS.items()}
    inspirations = [i for i in every if show not in LOOK_FILTERS or LOOK_FILTERS[show](i)]
    if sort == "oldest":
        inspirations.reverse()
    elif sort == "cheapest":

        def cheapest(i: Inspiration) -> float:
            total = totals[i.id]
            return total.best if total else float("inf")

        inspirations.sort(key=cheapest)
    return templates.TemplateResponse(
        request,
        "inspirations/list.html",
        {
            "inspirations": inspirations,
            "every": every,
            "totals": totals,
            "counts": counts,
            "show": show,
            "sort": sort,
            "source": source,
            "q": q,
            "url": url,
            "known": known,
            "deals": {i.id for i in every if LOOK_FILTERS["deal"](i)},
            "pending": [i for i in every if i.needs_shopping],
            "error": error,
        },
    )


@router.post("/shop-all")
def shop_all(session: SessionDep, background: BackgroundTasks, source: Annotated[str, Form()] = ""):
    """Shop every look (of one post, if given) with something nobody searched for yet."""
    query = select(Inspiration).options(WITH_PRODUCTS)
    if source:
        query = query.where(Inspiration.source == source)
    start_looks(background, session, [i for i in session.exec(query) if i.needs_shopping])
    return list_url(source=source)


@router.post("")
def create_inspiration(
    session: SessionDep,
    background: BackgroundTasks,
    photo: Annotated[UploadFile, File()],
    source: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    try:
        path = save_image(photo, "inspirations")
    except NotAnImage as exc:
        return list_url(str(exc))
    if path is None:
        return list_url("Choose a photo first")
    inspiration = add_inspiration(session, path, source, notes)
    start_new_looks(background, session, [inspiration])
    return detail_url(inspiration.id)


@router.post("/import")
def import_link(
    session: SessionDep,
    background: BackgroundTasks,
    url: Annotated[str, Form()],
    notes: Annotated[str, Form()] = "",
    every_photo: Annotated[bool, Form()] = False,
):
    try:
        created = import_from_url(session, url, notes, every_photo)
    except AlreadyImported as exc:
        return list_url(source=exc.source, known="1")
    except URLImportError as exc:
        return list_url(f"Import failed: {exc}", url=url)
    start_new_looks(background, session, created)
    if len(created) > 1:
        return list_url(source=created[0].source)
    return detail_url(created[0].id)


@router.get("/progress")
def looks_progress(session: SessionDep, id: Annotated[list[int], Query()]):
    """List-page poll: 204 while these looks are all still working, else a page reload."""
    statuses = session.exec(select(Inspiration.status).where(col(Inspiration.id).in_(id))).all()
    if len(statuses) == len(set(id)) and all(status in WORKING for status in statuses):
        return Response(status_code=204)
    return Response(headers=RELOAD)


@router.get("/{inspiration_id}/progress")
def look_progress(request: Request, session: SessionDep, inspiration_id: int, seen: str = ""):
    """Look-page poll: the progress banner while the stage is unchanged, else a reload."""
    inspiration = get_or_404(session, Inspiration, inspiration_id)
    if inspiration.status.value != seen or not inspiration.is_working:
        return Response(headers=RELOAD)
    return progress_banner(request, inspiration)


def progress_banner(request: Request, inspiration: Inspiration):
    return templates.TemplateResponse(
        request, "inspirations/_progress.html", {"inspiration": inspiration}
    )


@router.get("/{inspiration_id}")
def show_inspiration(request: Request, session: SessionDep, inspiration_id: int, error: str = ""):
    inspiration = session.exec(
        select(Inspiration).where(Inspiration.id == inspiration_id).options(WITH_PRODUCTS)
    ).first()
    if inspiration is None:
        raise HTTPException(status_code=404, detail="Inspiration not found")
    matches = similar_items(session, inspiration.pieces, limit=8)
    label = look_label(inspiration.id)
    active = [job for job in jobs.all_jobs() if job.active]
    jobs_by_piece: dict[int, list] = {}
    for job in active:
        if job.piece_id is not None:
            jobs_by_piece.setdefault(job.piece_id, []).append(job)
    siblings = []
    if inspiration.source:
        siblings = session.exec(
            select(Inspiration.id, Inspiration.photo, Inspiration.title)
            .where(Inspiration.source == inspiration.source)
            .order_by(col(Inspiration.id))
        ).all()
    place = next((n for n, s in enumerate(siblings) if s.id == inspiration.id), 0)
    undecided = [
        piece
        for piece in inspiration.pieces
        if piece.base.decision == Decision.NONE and best_offer(piece)
    ]
    return templates.TemplateResponse(
        request,
        "inspirations/detail.html",
        {
            "inspiration": inspiration,
            "pieces": list(zip(inspiration.pieces, matches, strict=True)),
            "total": look.look_total(inspiration),
            "usage": usage_by_label(label).get(label),
            "look_jobs": [job for job in active if job.inspiration_id == inspiration.id],
            "jobs_by_piece": jobs_by_piece,
            "working": inspiration.is_working,
            "siblings": siblings if len(siblings) > 1 else [],
            "previous": siblings[place - 1] if place else None,
            "next": siblings[place + 1] if place + 1 < len(siblings) else None,
            "undecided": len(undecided),
            "muted": muted_kinds(session),
            "found": results.last_results(session, [p.base.id for p in inspiration.pieces]),
            "news_of": results.news_of,
            "deep_jobs": [
                job
                for job in active
                if job.inspiration_id == inspiration.id and job.piece_id is not None
            ],
            "error": error,
        },
    )


@router.post("/{inspiration_id}/analyze")
def reanalyze(
    session: SessionDep,
    background: BackgroundTasks,
    inspiration_id: int,
    mode: Annotated[str, Form()] = "",
):
    """Break the look down again from scratch, then search shops for the new pieces."""
    inspiration = get_or_404(session, Inspiration, inspiration_id)
    start_looks(background, session, [inspiration], reanalyse=True, mode=mode)
    return detail_url(inspiration_id)


@router.post("/{inspiration_id}/shop")
def shop_again(
    session: SessionDep,
    background: BackgroundTasks,
    inspiration_id: int,
    mode: Annotated[str, Form()] = "",
):
    """Search shops again for the current pieces (keeps products found earlier).

    A thorough search goes piece by piece, so that it can wait for the usage limit, and
    leaves out the pieces that had one, unless all of them did."""
    inspiration = get_or_404(session, Inspiration, inspiration_id)
    if mode == THOROUGH and inspiration.pieces and not inspiration.is_working:
        if ai_enabled():
            look.start_queue(inspiration.to_deepen or inspiration.distinct, "search", mode)
        return detail_url(inspiration_id)
    start_looks(background, session, [inspiration], mode=mode)
    return detail_url(inspiration_id)


@router.post("/{inspiration_id}/cancel")
def cancel_look(request: Request, session: SessionDep, inspiration_id: int):
    """Stop every search running or waiting for this look."""
    inspiration = get_or_404(session, Inspiration, inspiration_id)
    running = jobs.active_for(inspiration_id=inspiration_id)
    for job in running:
        jobs.cancel(job.id)
    if inspiration.is_working and not running:  # left over from a stopped server
        look.set_status(session, inspiration, LookStatus.IDLE, look.CANCELLED)
        if from_htmx(request):
            return Response(headers=RELOAD)
    if from_htmx(request):
        return progress_banner(request, inspiration)
    return detail_url(inspiration_id)


@router.post("/{inspiration_id}/delete")
def delete_inspiration(session: SessionDep, inspiration_id: int):
    inspiration = get_or_404(session, Inspiration, inspiration_id)
    media = [inspiration.photo, *(piece.crop for piece in inspiration.pieces)]
    look.delete_products(session, inspiration)
    session.delete(inspiration)
    session.commit()
    for path in media:
        delete_media(path)
    return redirect("/inspirations")


@router.post("/{inspiration_id}/pieces")
def add_piece(session: SessionDep, inspiration_id: int, data: Annotated[PieceBase, Form()]):
    get_or_404(session, Inspiration, inspiration_id)
    session.add(InspirationPiece(**data.model_dump(), inspiration_id=inspiration_id))
    session.commit()
    return detail_url(inspiration_id)


@router.post("/pieces/{piece_id}")
def update_piece(session: SessionDep, piece_id: int, data: Annotated[PieceBase, Form()]):
    piece = get_or_404(session, InspirationPiece, piece_id)
    piece.sqlmodel_update(data.model_dump())
    session.commit()
    return detail_url(piece.inspiration_id)


@router.post("/pieces/{piece_id}/delete")
def delete_piece(session: SessionDep, piece_id: int):
    piece = get_or_404(session, InspirationPiece, piece_id)
    inspiration_id, crop = piece.inspiration_id, piece.crop
    session.delete(piece)
    session.commit()
    delete_media(crop)
    return detail_url(inspiration_id)


@router.post("/pieces/{piece_id}/owned")
def own_piece(
    request: Request,
    session: SessionDep,
    piece_id: int,
    item_id: Annotated[str, Form()] = "",
    to: Annotated[str, Form()] = "none",
):
    """ "Use mine": the owner has the piece, or one like it. An empty item takes that back,
    to the decision ``to`` it had before."""
    piece = get_or_404(session, InspirationPiece, piece_id)
    base, was = piece.base, piece.base.decision
    undo = {"url": f"/inspirations/pieces/{piece_id}/owned"}
    if item_id.isdigit():
        item = get_or_404(session, Item, int(item_id))
        decide(piece, Decision.BOUGHT)
        base.owned_item_id = item.id
        text = f"Using yours: {item.name}"
        undo["values"] = {"item_id": "", "to": was.value or "none"}
    else:
        before = base.owned_item_id
        decide(piece, Decision(to) if to in list(Decision) else Decision.NONE)
        base.owned_item_id = None
        wanted = base.decision == Decision.WANT
        text = f"{'Wanted' if wanted else 'Not using yours'}: {base.name}"
        undo["values"] = {"item_id": before or ""}
    session.add(base)
    session.commit()
    if from_htmx(request):
        return event("owned", piece=base.id, text=text, undo=undo)
    return redirect(f"/inspirations/{piece.inspiration_id}#piece-{piece_id}")
