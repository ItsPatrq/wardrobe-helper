"""Find owned items that resemble a described piece (no AI needed)."""

import heapq
import re
from collections.abc import Iterable

from sqlmodel import Session, select

from wardrobe.models import Item, ItemStatus, PieceBase

STOPWORDS = {"a", "an", "the", "and", "with", "of", "in", "for", "men", "mens"}


def tokens(*texts: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", " ".join(texts).lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 1}


def similar_items(
    session: Session, pieces: Iterable[PieceBase], limit: int = 3
) -> list[list[Item]]:
    """For each piece, the owned items of the same category sharing the most words with it.

    Colour words weigh three times as much as words about the kind of garment.
    """
    pieces = list(pieces)
    categories = {piece.category for piece in pieces}
    owned = session.exec(
        select(Item).where(Item.status == ItemStatus.OWNED, Item.category.in_(categories))
    ).all()
    item_words = [
        (item, tokens(item.color), tokens(item.name, item.subcategory, item.material, item.tags))
        for item in owned
    ]
    results = []
    for piece in pieces:
        colour, kind = tokens(piece.color), tokens(piece.name, piece.material, piece.fit)
        scored = [
            (3 * len(colour & item_colour) + len(kind & item_kind), item.id, item)
            for item, item_colour, item_kind in item_words
            if item.category == piece.category
        ]
        results.append([item for points, _, item in heapq.nlargest(limit, scored) if points])
    return results
