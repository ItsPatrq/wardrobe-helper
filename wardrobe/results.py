"""What a finished search changed: the best buy before and after it, in one sentence.

Every search of a piece notes the best buy when it begins and when it ends (on its
``JobRecord``), so that Searches, Home, a look and decide mode can all say the same thing.
"""

import time
from collections.abc import Iterable

from sqlmodel import Session, col, select

from wardrobe.buying import best_offer, rank, shop_label
from wardrobe.config import get_settings
from wardrobe.jobs import Job
from wardrobe.models import Decision, InspirationPiece, JobRecord, Product

RECENT = 7 * 24 * 3600  # how long a result counts as news, in seconds


def note_before(job: Job, piece: InspirationPiece) -> None:
    best = best_offer(piece)
    job.best_before, job.price_before = (best.id, best.local_total) if best else (None, None)


def note_after(job: Job, piece: InspirationPiece) -> None:
    """The offer the owner picked stays the best buy; a cheaper one is only mentioned."""
    offers = [p for p in piece.offers() if p.buyable]
    best = best_offer(piece)
    job.kept_pick = False
    if best and best.id == piece.base.chosen_id:
        first = min(offers, key=rank)
        if first.local_total < best.local_total:
            best, job.kept_pick = first, True
    job.best_after, job.price_after = (best.id, best.local_total) if best else (None, None)
    job.shop_after = shop_label(best) if best else ""
    job.new_offers = sum(is_new(p, job.started) for p in piece.offers())


def is_new(product: Product, since: float | None) -> bool:
    """Whether the offer was found by the search that began at ``since``."""
    return since is not None and product.created_at.astimezone().timestamp() >= since


def outcome(job: Job | JobRecord) -> str:
    """ "found", "cheaper", "better", "same" or "nothing"; "" when it was not noted."""
    if job.new_offers is None or job.finished is None:
        return ""
    if job.price_after is None:
        return "nothing"
    if job.price_before is None:
        return "found"
    if job.best_after == job.best_before:
        return "same"
    return "cheaper" if job.price_after < job.price_before else "better"


GOOD_NEWS = ("found", "cheaper", "better")


def sentence(job: Job | JobRecord) -> str:
    """For example "Cheaper: 22,00 zł, was 117,99 zł · 9 new offers"."""
    from wardrobe.web import format_money

    def money(value: float) -> str:
        return format_money(value, get_settings().currency)

    kind = outcome(job)
    if not kind:
        return ""
    n = job.new_offers
    new = f" · {n} new offer{'' if n == 1 else 's'}" if n else ""
    if kind == "nothing":
        return "Nothing to buy yet" + (f"{new}, none you can buy" if n else "")
    price = money(job.price_after)
    if kind == "found":
        text = f"Found one: {price} at {job.shop_after}"
    elif job.kept_pick:
        text = f"Your pick stays. A cheaper one: {price}"
    elif kind == "cheaper":
        text = f"Cheaper: {price}, was {money(job.price_before)}"
    elif kind == "better":
        text = f"New best buy: {price}, was {money(job.price_before)}"
    else:
        text = f"Best buy stays {price}"
    return text + new


def last_results(session: Session, piece_ids: Iterable[int]) -> dict[int, JobRecord]:
    """The latest finished search of each of these (base) pieces, when it was noted."""
    query = (
        select(JobRecord)
        .where(col(JobRecord.piece_id).in_(set(piece_ids)), col(JobRecord.new_offers).is_not(None))
        .order_by(col(JobRecord.id))
    )
    return {record.piece_id: record for record in session.exec(query)}


def news_of(piece: InspirationPiece, record: JobRecord | None) -> str:
    """The sentence for a piece still to be decided, while it is recent good news about the
    offer that is its best buy now; else ""."""
    base = piece.base
    if record is None or base.decision != Decision.NONE or outcome(record) not in GOOD_NEWS:
        return ""
    if time.time() - record.finished > RECENT:
        return ""
    best = best_offer(base)
    if not record.kept_pick and (best is None or best.id != record.best_after):
        return ""  # the offer went away, or another one was picked since
    return sentence(record)


def summary(jobs: Iterable[Job]) -> str:
    """Several searches in one line: "3 cheaper, 1 found, 2 with nothing better"."""
    kinds = [outcome(job) for job in jobs]
    parts = [
        (kinds.count("found"), "found"),
        (kinds.count("cheaper"), "cheaper"),
        (kinds.count("better"), "with a new best buy"),
        (kinds.count("same") + kinds.count("nothing"), "with nothing better"),
    ]
    return ", ".join(f"{n} {text}" for n, text in parts if n)
