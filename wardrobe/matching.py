"""Find owned items that resemble a described piece (no AI needed)."""

import re
from collections.abc import Iterable

from sqlmodel import Session, select

from wardrobe.models import Item, ItemStatus, PieceBase

STOPWORDS = {"a", "an", "the", "and", "with", "of", "in", "for", "men", "mens", "men's"}


def tokens(*texts: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", " ".join(texts).lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 1}


def score(piece: PieceBase, item: Item) -> int:
    if item.category != piece.category:
        return 0
    colour = len(tokens(piece.color) & tokens(item.color)) * 3
    kind = len(
        tokens(piece.name, piece.material, piece.fit)
        & tokens(item.name, item.subcategory, item.material, item.tags)
    )
    return 1 + colour + kind


def similar_items(
    session: Session, pieces: Iterable[PieceBase], limit: int = 3
) -> list[list[Item]]:
    """For each piece, the best matching owned items (same category, ranked by overlap)."""
    owned = session.exec(select(Item).where(Item.status == ItemStatus.OWNED)).all()
    results = []
    for piece in pieces:
        ranked = sorted(((score(piece, item), item) for item in owned), key=lambda p: -p[0])
        results.append([item for points, item in ranked[:limit] if points > 1])
    return results
