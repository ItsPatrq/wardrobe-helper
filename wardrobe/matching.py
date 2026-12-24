"""Find owned items that resemble a described piece (no AI needed)."""

import heapq
import re
from collections.abc import Iterable

from sqlmodel import Session, select

from wardrobe.models import Category, Item, ItemStatus, PieceBase

STOPWORDS = {"a", "an", "the", "and", "with", "of", "in", "for", "men", "mens"}


def tokens(*texts: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", " ".join(texts).lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 1}


LIGHT, DARK = {"light", "pale"}, {"dark", "deep"}
SHADES = LIGHT | DARK | {"mid", "very", "bright", "off", "heather", "washed", "wash"}
PATTERNS = {"plaid", "check", "checked", "striped", "stripes", "camo", "floral", "flannel"}
MATERIALS = {"leather", "suede", "denim", "down", "puffer", "wool", "fleece", "shearling"}


def kind_words(thing: Item | PieceBase) -> set[str]:
    """The noun that says what it is: "belt" for "Brown leather belt, wide". Plurals count
    as the same, and so does the item's type."""
    name = re.split(r"[,(/]| with | in | worn | over ", thing.name.lower())[0].split()
    kind = getattr(thing, "subcategory", "").lower().split()
    return {words[-1].strip(".").removesuffix("s") for words in (name, kind) if words}


def main_colour(thing: Item | PieceBase) -> set[str]:
    """Words of the first colour named: a belt's "black, silver buckle" is black."""
    return tokens(re.split(r"[,(/;]| with | and ", thing.color.lower())[0])


def likely_same(piece: PieceBase, item: Item) -> bool:
    """Whether the item does the job of the piece: the same kind of thing, in the same main
    colour, plain or patterned alike, and for a jacket of the same material."""
    colour, own = main_colour(piece), main_colour(item)
    if not (colour & own - SHADES and kind_words(piece) & kind_words(item)):
        return False
    if (colour & LIGHT and own & DARK) or (colour & DARK and own & LIGHT):
        return False
    words = tokens(piece.name, piece.material), tokens(item.name, item.material)
    if bool(words[0] & PATTERNS) != bool(words[1] & PATTERNS):
        return False
    made_of = [w & MATERIALS for w in words]
    return piece.category != Category.OUTERWEAR or not all(made_of) or bool(made_of[0] & made_of[1])


def owned_like(piece: PieceBase, matches: Iterable[Item]) -> Item | None:
    """The first of these items that is much like the piece: is another one needed?"""
    return next((item for item in matches if likely_same(piece, item)), None)


# Categories of very different things: a belt is no match for sunglasses of its colour.
MIXED = (Category.ACCESSORY, Category.BAG, Category.OTHER)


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
            and (item.category not in MIXED or kind_words(piece) & kind_words(item))
        ]
        results.append([item for points, _, item in heapq.nlargest(limit, scored) if points])
    return results
