"""Kinds of piece: comparing the 14 belts of 14 looks at once, and kinds the owner skips."""

import re

from sqlmodel import Session, col, select

from wardrobe.buying import BuyRow, to_decide
from wardrobe.matching import kind_words
from wardrobe.models import Decision, InspirationPiece, PieceBase
from wardrobe.profile import get_profile

FEWEST = 3  # pieces of a kind that make comparing them worthwhile
# Everyday names: the last of these words in a name says what the piece is.
NOUNS = {
    "jean", "trouser", "pant", "chino", "short", "boardshort", "jogger", "sweatpant", "tight",
    "belt", "watch", "watche", "wristwatch", "smartwatch", "bracelet", "bangle", "cuff",
    "necklace", "ring", "earring", "sock", "sunglasse", "glasse", "scarf", "boot", "sneaker",
    "trainer", "loafer", "shoe", "clog", "bag", "backpack", "duffle", "cap", "beanie", "hat",
    "t-shirt", "tshirt", "tee", "shirt", "overshirt", "henley", "hoodie", "sweater", "jumper",
    "cardigan", "sweatshirt", "jacket", "coat",
}  # fmt: skip
# Two words that together are something else than the second one alone.
PAIRS = {
    "ear cuff": "earring", "optical glasses": "glasse", "running shoes": "sneaker",
    "tank top": "tank top",
}  # fmt: skip
SAME = {
    "wristwatch": "watch", "smartwatch": "watch", "watche": "watch",
    "trainer": "sneaker", "tee": "t-shirt", "tshirt": "t-shirt", "pant": "trouser",
    "chino": "trouser", "jumper": "sweater", "boardshort": "short", "duffle": "bag",
    "cuff": "bracelet", "bangle": "bracelet", "tank": "tank top",
}  # fmt: skip
PLURALS = {"watch": "watches", "scarf": "scarves", "t-shirt": "T-shirts"}
PAIRS_OF = ("jean", "short", "trouser", "sunglasse", "glasse", "tight")  # always plural


def kind_of(piece: PieceBase) -> str:
    """Like "belt"; "" for a name that says nothing. Of "Chelsea / ankle boots" the part that
    names a known thing counts; without one, the last word of the first part."""
    name = re.split(r"[,(]| with | in | worn | over ", piece.name.lower())[0]
    for words, kind in PAIRS.items():
        if words in name:
            return kind
    for part in name.split("/"):
        for word in reversed(part.split()):
            if (word := word.strip(".").removesuffix("s")) in NOUNS:
                return SAME.get(word, word)
    word = next(iter(sorted(kind_words(piece))), "")
    return SAME.get(word, word)


def plural(kind: str) -> str:
    return PLURALS.get(kind, f"{kind}s")


def counted(number: int, kind: str) -> str:
    """ "14 belts", "1 belt" (jeans and other pairs stay plural)."""
    one = number == 1 and kind not in PAIRS_OF
    return f"{number} {plural(kind).removesuffix('s') if one else plural(kind)}"


def by_kind(rows: list[BuyRow]) -> list[tuple[str, list[BuyRow]]]:
    """The pieces to decide that have others of their kind: (kind, rows), largest first."""
    groups: dict[str, list[BuyRow]] = {}
    for row in to_decide(rows):
        if kind := kind_of(row.piece):
            groups.setdefault(kind, []).append(row)
    alike = [(kind, members) for kind, members in groups.items() if len(members) >= FEWEST]
    return sorted(alike, key=lambda group: (-len(group[1]), group[0]))


# ---- Kinds the owner does not want searched ----


def muted_kinds(session: Session) -> list[str]:
    return [kind for kind in get_profile(session).muted_kinds.split(",") if kind]


def _save(session: Session, kinds: list[str]) -> None:
    profile = get_profile(session)
    profile.muted_kinds = ",".join(sorted(set(kinds)))
    session.add(profile)
    session.commit()


def mute(session: Session, kind: str) -> None:
    """New looks still list pieces of this kind, but they are skipped and not searched."""
    if kind:
        _save(session, [*muted_kinds(session), kind])


def unmute(session: Session, kind: str) -> None:
    """Search the kind again in new looks. Pieces that were skipped without a search go
    back to undecided; those the owner skipped after seeing offers stay skipped."""
    _save(session, [k for k in muted_kinds(session) if k != kind])
    skipped = select(InspirationPiece).where(
        InspirationPiece.decision == Decision.SKIP, col(InspirationPiece.same_as_id).is_(None)
    )
    for piece in session.exec(skipped).all():
        if kind_of(piece) == kind and not piece.searched:
            piece.decision = Decision.NONE
            session.add(piece)
    session.commit()


def skip_muted(session: Session, pieces: list[InspirationPiece]) -> list[InspirationPiece]:
    """Mark the undecided pieces of muted kinds as skipped; return the pieces to search."""
    muted = set(muted_kinds(session))
    wanted = []
    for piece in pieces:
        base = piece.base
        if kind_of(base) in muted and base.decision == Decision.NONE and not base.searched:
            base.decision = Decision.SKIP
            session.add(base)
        elif not (kind_of(base) in muted and base.decision == Decision.SKIP):
            wanted.append(piece)
    session.commit()
    return wanted
