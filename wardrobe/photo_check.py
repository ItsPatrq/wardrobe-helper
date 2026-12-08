"""Checking found offers against the photo: does the product really look like the piece?

Web searches return products that only share the category and colour (a plain white
tank top for an open-knit one). After a search, the product photos are downloaded and
compared with the piece cut out of the look; offers without the piece's signature
features, or that do not look alike, are hidden (listed with the reason, restorable).
The exact item only has to look alike (the shop photo may show another angle).
"""

import shutil
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
from pydantic import BaseModel, Field
from sqlmodel import Session

from wardrobe import jobs
from wardrobe.ai import AI, AIError
from wardrobe.config import get_settings
from wardrobe.models import InspirationPiece, Match, Product
from wardrobe.pricing import http_client

MAX_PHOTO_BYTES = 6_000_000
IMAGE_TYPES = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"
}  # fmt: skip


class Verdict(BaseModel):
    offer: int = Field(description="The offer number given in the list")
    looks_alike: bool = Field(description="Would someone see it as the piece in the photo?")
    has_signature: bool = Field(description="Does it clearly have every signature feature?")
    reason: str = Field(description="One short sentence")


class PhotoCheck(BaseModel):
    verdicts: list[Verdict]


@dataclass
class Check:
    """One piece's offers, ready for the AI (prepared without holding a database session)."""

    needs_signature: bool
    product_ids: list[int]
    prompt: str
    photos: list[Path]
    folder: Path


def download(url: str, folder: Path, name: str, client: httpx.Client) -> Path | None:
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError:
        return None
    suffix = IMAGE_TYPES.get(response.headers.get("content-type", "").split(";")[0].strip())
    if suffix is None or len(response.content) > MAX_PHOTO_BYTES:
        return None
    path = folder / f"{name}{suffix}"
    path.write_bytes(response.content)
    return path


def prepare(piece: InspirationPiece, products: Sequence[Product], reference: Path) -> Check:
    folder = Path(tempfile.mkdtemp(prefix="photo-check-", dir=get_settings().data_dir))
    photos, lines = [reference], []
    with http_client() as client:
        for number, product in enumerate(products, 1):
            photo = None
            if product.image_url:
                photo = download(product.image_url, folder, str(number), client)
            if photo:
                photos.append(photo)
            shown = f"photo {len(photos)}" if photo else "no photo, judge from the text"
            lines.append(
                f"Offer {number} ({shown}): {product.title} — {product.shop}; "
                f"kind: {product.match.value}; seller's/searcher's note: {product.note}"
            )
    prompt = (
        f"Photo 1 is the piece from an outfit photo: {piece.name} ({piece.color}, "
        f"{piece.material}, {piece.fit}). Signature features any match must have: "
        f"{piece.signature or 'none (a plain basic); judge colour, cut and fabric'}.\n\n"
        "For each offer below decide whether it looks like the piece (someone would take "
        "it for the same thing at a glance) and whether it has every signature feature. "
        + (
            "Be strict: same category and colour alone is not enough. Judge only what the "
            "offer's photo or text shows: a feature that cannot be confirmed (no photo, the "
            "text does not say) still counts as present; reject only what visibly or "
            "explicitly differs."
            if piece.signature
            else "It is a plain piece, maybe partly hidden in photo 1: it looks alike when the "
            "kind, colour and overall cut agree; only reject clear mismatches."
        )
        + "\n\n"
        + "\n".join(lines)
    )
    return Check(bool(piece.signature), [p.id for p in products], prompt, photos, folder)


def judge(check: Check, ai: AI, model: str | None = None) -> PhotoCheck:
    """The AI call alone, so several pieces can be checked in parallel.

    A failed check keeps every offer: better unchecked offers than none.
    """
    try:
        return ai.extract(PhotoCheck, check.prompt, images=check.photos, effort="low", model=model)
    except AIError:
        return PhotoCheck(verdicts=[])
    finally:
        shutil.rmtree(check.folder, ignore_errors=True)


def keep(product: Product, verdict: Verdict | None, needs_signature: bool = True) -> bool:
    if verdict is None:
        return True  # not judged: leave it
    if product.match == Match.EXACT or not needs_signature:
        return verdict.looks_alike
    return verdict.looks_alike and verdict.has_signature


def apply(session: Session, check: Check, result: PhotoCheck) -> int:
    """Hide the offers that failed; return how many (not committed).

    They stay listed as "turned down by the photo check" with the reason, untracked.
    """
    verdicts = {v.offer: v for v in result.verdicts}
    removed = 0
    for number, product_id in enumerate(check.product_ids, 1):
        product = session.get(Product, product_id)
        if product is None:
            continue
        verdict = verdicts.get(number)
        if not keep(product, verdict, check.needs_signature):
            product.photo_rejection = verdict.reason if verdict else "did not match"
            product.tracked = False
            session.add(product)
            removed += 1
    return removed


def check_offers(
    session: Session,
    piece: InspirationPiece,
    products: Sequence[Product],
    reference: Path | None,
    ai: AI,
    model: str | None = None,
) -> int:
    """Compare new offers with the piece's photo and hide those that do not match."""
    products = [p for p in products if p.id is not None and session.get(Product, p.id)]
    if not products or reference is None:
        return 0
    check = prepare(piece, products, reference)
    removed = apply(session, check, judge(check, ai, model))
    session.commit()
    return removed


def check_many(
    session: Session,
    work: Sequence[tuple[InspirationPiece, Sequence[Product], Path | None]],
    ai: AI,
    run_parallel: Callable,
    model: str | None = None,
) -> int:
    """``check_offers`` for several pieces, the AI calls run through ``run_parallel``."""
    checks = [
        prepare(piece, live, reference)
        for piece, products, reference in work
        if reference is not None
        and (live := [p for p in products if p.id is not None and session.get(Product, p.id)])
    ]
    results = run_parallel(jobs.in_context(lambda check: judge(check, ai, model)), checks)
    pairs = zip(checks, results, strict=True)
    removed = sum(apply(session, check, result) for check, result in pairs)
    session.commit()
    return removed
