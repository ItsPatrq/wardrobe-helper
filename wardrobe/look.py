"""Shop the look: break an inspiration photo down into pieces, then find every piece in
shops — the exact item when it can be identified, alternatives, the cheapest
lookalikes and second-hand listings.

This is the app's core flow. It runs after every upload or link import, in the
background for the web app (the page polls ``Inspiration.status``) and inline for the
CLI. AI calls for the pieces run in parallel; all database writes stay on one thread.
"""

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlmodel import Session, col, select

from wardrobe import ai as ai_module
from wardrobe import jobs, limits, results, transcribe
from wardrobe.ai import AI, AIError, LimitReached, SearchCancelled
from wardrobe.buying import best_offer
from wardrobe.config import get_settings
from wardrobe.db import get_engine
from wardrobe.inspirations import analyze
from wardrobe.kinds import skip_muted
from wardrobe.models import WORKING, Inspiration, InspirationPiece, LookStatus, Product
from wardrobe.photo_check import check_many
from wardrobe.shopping import (
    QUICK,
    ProductSearch,
    SearchMode,
    find_lookalikes,
    find_products,
    mode_model,
    reference_photo,
    run_search,
    save_products,
    search_mode,
    search_prompts,
    verify,
)

logger = logging.getLogger(__name__)

PARALLEL_SEARCHES = 4  # product searches per look
PARALLEL_LOOKS = 2  # looks processed at once (each runs its own searches)
# Shared by every batch: uploads each start their own, and nine looks at once ran the
# database connection pool dry (each look holds a session for minutes).
_look_slots = threading.BoundedSemaphore(PARALLEL_LOOKS)
_queue_turn = threading.Lock()  # queues of piece searches take turns, one piece at a time


def set_status(session: Session, inspiration: Inspiration, status: LookStatus, detail: str = ""):
    """Record progress and commit (together with any pending changes)."""
    inspiration.status, inspiration.status_detail = status, detail
    session.add(inspiration)
    session.commit()
    if job := jobs.get(jobs.CURRENT_JOB.get() or 0):
        job.title = inspiration.title or job.title  # known once the look was identified
        if status == LookStatus.FAILED:
            job.error = detail[:300]
        jobs.set_stage(job, detail or STAGES.get(status, status.value))


STAGES = {
    LookStatus.QUEUED: "waiting",
    LookStatus.ANALYSING: "identifying pieces",
    LookStatus.SHOPPING: "searching shops",
}
CANCELLED = "Cancelled — nothing more was searched; offers found before that are kept"


def look_job(inspiration: Inspiration) -> jobs.Job:
    """The look's waiting or running job, or a new one."""
    for job in jobs.active_for(inspiration_id=inspiration.id):
        if job.kind == "look":
            return job
    title = inspiration.title or f"Your new look · {inspiration.created_at:%H:%M}"
    return jobs.start(
        "look", title, f"/inspirations/{inspiration.id}", inspiration_id=inspiration.id
    )


def queue(session: Session, inspirations: list[Inspiration]) -> list[int]:
    """Mark inspirations as waiting to be processed; return their ids.

    Looks already being processed are left alone, so a second click cannot start a
    duplicate run. Returns [] without AI.
    """
    if not ai_module.ai_enabled():
        return []
    inspirations = [inspiration for inspiration in inspirations if not inspiration.is_working]
    for inspiration in inspirations:
        inspiration.status, inspiration.status_detail = LookStatus.QUEUED, ""
        session.add(inspiration)
        look_job(inspiration)  # listed (and cancellable) while it waits
    session.commit()
    return [inspiration.id for inspiration in inspirations]


def shop_pieces(
    session: Session, inspiration: Inspiration, ai: AI, mode: SearchMode = QUICK
) -> list[str]:
    """Search products for every piece in parallel; return per-piece error messages.

    A piece shared with another look that was already searched is not searched again.
    New offers are price-checked on the shop pages, then compared with the photo.
    """
    new = [piece for piece in inspiration.pieces if not (piece.same_as and piece.searched)]
    pieces = list({piece.base.id: piece.base for piece in skip_muted(session, new)}.values())
    photos = [reference_photo(piece) for piece in pieces]
    prompts = [search_prompts(piece, mode, lookalike_ceiling=False) for piece in pieces]

    def search(job: tuple[list[str], Path | None]) -> ProductSearch | AIError:
        piece_prompts, photo = job
        while True:
            try:
                return run_search(piece_prompts, ai, photo, mode)
            except LimitReached as exc:
                running = jobs.get(jobs.CURRENT_JOB.get() or 0)
                if running is None or not pause_for_limit(running, str(exc)):
                    return exc
            except AIError as exc:
                return exc

    errors, found = [], {}
    with ThreadPoolExecutor(PARALLEL_SEARCHES) as pool:
        results = pool.map(jobs.in_context(search), zip(prompts, photos, strict=True))
        for done, (piece, result) in enumerate(zip(pieces, results, strict=True), 1):
            if isinstance(result, AIError):
                errors.append(f"{piece.name}: {result}")
            else:
                found[piece.id] = save_products(session, piece, result)
                piece.note_depth(mode.name)
            detail = f"Searching shops: {done} of {len(pieces)} pieces"
            set_status(session, inspiration, LookStatus.SHOPPING, detail)  # commits products too
    set_status(session, inspiration, LookStatus.SHOPPING, "Checking prices on shop pages")
    verify(session, [product for products in found.values() for product in products])
    for piece in pieces:  # shows where offers are lost: the search or the page check
        products = found.get(piece.id, [])
        kept = sum(1 for product in products if product in session)
        logger.info("Look %s, %s: %d found, %d left after the page check",
                    inspiration.id, piece.name, len(products), kept)  # fmt: skip
    set_status(session, inspiration, LookStatus.SHOPPING, "Comparing offers with the photo")
    work = [
        (piece, found.get(piece.id, []), photo) for piece, photo in zip(pieces, photos, strict=True)
    ]
    with ThreadPoolExecutor(PARALLEL_SEARCHES) as pool:
        check_many(session, work, ai, pool.map, mode_model(mode))
    return errors


def process_one(
    session: Session,
    inspiration: Inspiration,
    ai: AI,
    reanalyse: bool = False,
    shop: bool = True,
    mode: SearchMode = QUICK,
):
    """Break the look down (if needed or asked) and, with ``shop``, search every piece.

    Re-analysis replaces the pieces; products of the old pieces that the new search
    finds again move to the new pieces (keeping their price history), the rest are
    removed so they are not price-checked forever.
    """
    old_products: list[int] = []
    try:
        if reanalyse or not inspiration.pieces:
            add_transcript(session, inspiration)
            old_products = [p.id for piece in inspiration.pieces for p in piece.products]
            set_status(session, inspiration, LookStatus.ANALYSING, "Identifying every piece")
            while True:
                try:
                    analyze(session, inspiration, ai)
                    break
                except LimitReached as exc:
                    job = jobs.get(jobs.CURRENT_JOB.get() or 0)
                    if job is None or not pause_for_limit(job, str(exc)):
                        raise
                    set_status(
                        session, inspiration, LookStatus.ANALYSING, "Identifying every piece"
                    )
        errors = shop_pieces(session, inspiration, ai, mode) if shop and inspiration.pieces else []
        if jobs.cancelled():
            raise SearchCancelled()
        job = jobs.get(jobs.CURRENT_JOB.get() or 0)
        if job and errors and len(errors) >= len(inspiration.pieces):  # nothing was searched
            job.error = errors[0][:300]
        set_status(session, inspiration, LookStatus.DONE, "; ".join(errors)[:500])
    except SearchCancelled:
        set_status(session, inspiration, LookStatus.IDLE, CANCELLED)
    except AIError as exc:
        set_status(session, inspiration, LookStatus.FAILED, str(exc)[:500])
    except Exception as exc:  # a background job must never leave a look "working" forever
        logger.exception("Shop the look failed for inspiration %s", inspiration.id)
        session.rollback()
        set_status(session, inspiration, LookStatus.FAILED, f"Unexpected error: {exc}"[:500])
    finally:
        remove_orphans(session, old_products)


def add_transcript(session: Session, inspiration: Inspiration) -> None:
    """Transcribe the post's video once, when transcription is set up (optional)."""
    if not inspiration.video_url or inspiration.transcript or not transcribe.available():
        return
    set_status(session, inspiration, LookStatus.ANALYSING, "Transcribing the video")
    try:
        inspiration.transcript = transcribe.transcribe_url(inspiration.video_url) or "(no speech)"
    except Exception as exc:  # a missing transcript must not stop the look
        logger.warning("Could not transcribe the video of look %s: %s", inspiration.id, exc)
        return
    session.add(inspiration)
    session.commit()


def remove_orphans(session: Session, product_ids: list[int]) -> None:
    """Delete these products if they no longer belong to a piece."""
    if product_ids:
        orphans = select(Product).where(
            col(Product.id).in_(product_ids), col(Product.piece_id).is_(None)
        )
        for product in session.exec(orphans):
            session.delete(product)
        session.commit()


def process(
    inspiration_ids: list[int], reanalyse: bool = False, shop: bool = True, mode_name: str = ""
) -> None:
    """Background entry point: a few looks at a time, each with its own session."""
    mode = search_mode(mode_name)
    ai = ai_module.get_ai()
    if ai is None:
        return

    def run(inspiration_id: int) -> None:
        with _look_slots, Session(get_engine()) as session:
            inspiration = session.get(Inspiration, inspiration_id)
            if inspiration is None:
                return
            job = look_job(inspiration)
            if job.cancelled:  # cancelled while waiting
                set_status(session, inspiration, LookStatus.IDLE, CANCELLED)
                jobs.finish(job)
                return
            jobs.run_as(job, lambda: process_one(session, inspiration, ai, reanalyse, shop, mode))

    with ThreadPoolExecutor(PARALLEL_LOOKS) as pool:
        list(pool.map(run, inspiration_ids))


PIECE_SEARCHES = {"search": find_products, "lookalikes": find_lookalikes}


def start_piece_search(piece: InspirationPiece, kind: str, mode_name: str) -> jobs.Job | None:
    """Register a product search for one piece (run it with ``search_piece``).

    Returns None when the same search for the piece is already running.
    """
    mode = search_mode(mode_name)
    for job in jobs.active_for(piece_id=piece.base.id):
        if job.kind.startswith(kind):
            return None
    label = f"{kind} ({mode.name})"
    return jobs.start(
        label,
        piece.name,
        f"/inspirations/{piece.inspiration_id}#piece-{piece.id}",
        inspiration_id=piece.inspiration_id,
        piece_id=piece.base.id,
    )


def search_piece(job_id: int, piece_id: int, kind: str, mode_name: str) -> None:
    """Background entry point for one piece's search (see ``start_piece_search``)."""
    job = jobs.get(job_id)
    ai = ai_module.get_ai()
    if job is None or not job.active:  # cancelled while it waited
        return
    if ai is None or job.cancelled:
        jobs.finish(job, "" if job.cancelled else ai_module.NOT_CONFIGURED)
        return
    mode = search_mode(mode_name)

    def run() -> None:
        with Session(get_engine()) as session:
            piece = session.get(InspirationPiece, piece_id)
            if piece is None:
                return
            results.note_before(job, piece)
            while True:
                jobs.set_stage(job, "searching shops")
                try:
                    PIECE_SEARCHES[kind](session, piece, ai, mode)
                except SearchCancelled:
                    pass
                except LimitReached as exc:
                    if pause_for_limit(job, str(exc)):
                        continue  # the window was reset: search again
                    job.error = str(exc)[:300]
                except AIError as exc:
                    job.error = str(exc)[:300]
                break
            if not (job.error or job.cancelled):
                session.expire_all()
                results.note_after(job, piece)

    jobs.run_as(job, run)


def start_queue(pieces: list[InspirationPiece], kind: str, mode_name: str) -> threading.Thread:
    """Search these pieces one after another in the background (a queue of jobs).

    Every piece is listed (and cancellable) at once; a usage limit pauses the queue
    until the window resets instead of failing the remaining pieces.
    """
    queued = []
    for piece in pieces:
        if job := start_piece_search(piece, kind, mode_name):
            jobs.set_stage(job, "queued")
            queued.append((job.id, piece.id))

    def run() -> None:
        for job_id, piece_id in queued:
            with _queue_turn:
                search_piece(job_id, piece_id, kind, mode_name)

    thread = threading.Thread(target=run, name="search-queue", daemon=True)
    thread.start()
    return thread


MAX_PAUSE_SECONDS = 6 * 3600  # longer than a 5-hour window: the weekly limit, give up
PAUSE_POLL_SECONDS = 5
RESET_TIME = re.compile(r"resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)


def limit_resets_at(message: str, now: float | None = None) -> float:
    """When the usage limit that stopped a search resets (unix time).

    Claude Code's latest reading says it; otherwise the error text ("resets 5:40pm");
    otherwise half an hour from now.
    """
    now = time.time() if now is None else now
    reset = limits.latest().get("five_hour_resets") or 0
    if reset > now:
        return reset
    if found := RESET_TIME.search(message):
        hour, minute = int(found.group(1)), int(found.group(2) or 0)
        if (found.group(3) or "").lower() == "pm" and hour < 12:
            hour += 12
        elif (found.group(3) or "").lower() == "am" and hour == 12:
            hour = 0
        at = datetime.fromtimestamp(now).replace(hour=hour % 24, minute=minute, second=0)
        if at.timestamp() <= now:
            at += timedelta(days=1)
        return at.timestamp()
    return now + 1800


def pause_for_limit(job: jobs.Job, message: str) -> bool:
    """Wait until the usage window resets, showing it on the job; False when cancelled
    meanwhile or when the reset is too far away (then the job fails as before)."""
    resume_at = limit_resets_at(message) + 60  # a minute of slack after the reset
    if resume_at - time.time() > MAX_PAUSE_SECONDS:
        return False
    label = datetime.fromtimestamp(resume_at).strftime("%H:%M")
    jobs.set_stage(job, f"paused: usage limit reached, resumes at {label}")
    while time.time() < resume_at:
        if jobs.cancelled():
            return False
        _sleep(min(PAUSE_POLL_SECONDS, max(0.0, resume_at - time.time())))
    return not jobs.cancelled()


def _sleep(seconds: float) -> None:  # replaced in tests
    time.sleep(seconds)


def resume() -> threading.Thread | None:
    """Restart looks a stopped server left unfinished (their work is redone)."""
    if not ai_module.ai_enabled():
        return None
    with Session(get_engine()) as session:
        ids = list(session.exec(select(Inspiration.id).where(col(Inspiration.status).in_(WORKING))))
    if not ids:
        return None
    thread = threading.Thread(target=process, args=(ids,), name="resume-looks", daemon=True)
    thread.start()
    return thread


def delete_products(session: Session, inspiration: Inspiration) -> None:
    """Remove the products found for a look's pieces (call before deleting the look)."""
    for piece in inspiration.pieces:
        for product in piece.products:
            session.delete(product)


@dataclass
class LookTotal:
    """What recreating the whole look costs, in the configured currency."""

    originals: float  # cheapest original (1:1 item) per piece that has one
    originals_found: int  # pieces whose original is on sale somewhere
    best: float  # the best buy per piece, alternatives and second-hand included
    cheapest_new: float  # cheapest new option per piece
    priced_pieces: int
    pieces: int
    currency: str
    approximate: bool = False  # some prices were converted from another currency
    plus_shipping: bool = False  # some delivery costs are unknown and not included


def look_total(inspiration: Inspiration) -> LookTotal | None:
    pieces = list(inspiration.pieces)
    chosen = [product for p in pieces if (product := best_offer(p))]
    if not chosen:
        return None
    originals = [product for p in pieces if (product := p.cheapest_original)]
    new = [product for p in pieces if (product := p.cheapest_new)]
    used = chosen + originals + new
    return LookTotal(
        originals=round(sum(p.local_total for p in originals), 2),
        originals_found=len(originals),
        best=round(sum(p.local_total for p in chosen), 2),
        cheapest_new=round(sum(p.local_total for p in new), 2),
        priced_pieces=len(chosen),
        pieces=len(pieces),
        currency=get_settings().currency,
        approximate=any(p.converted for p in used),
        plus_shipping=any(p.shipping_cost is None for p in used),
    )
