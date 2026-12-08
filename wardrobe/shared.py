"""Shared pieces: the same item worn in several looks is searched once.

New looks link their pieces while being analysed (see ``wardrobe.inspirations``). This
module links pieces of looks analysed before that: the AI groups pieces that are the very
same item, one piece of each group keeps the offers and the others point to it.
"""

from pydantic import BaseModel, Field
from sqlmodel import Session

from wardrobe.ai import AI
from wardrobe.inspirations import known_pieces, piece_line
from wardrobe.models import InspirationPiece


class SameItems(BaseModel):
    ids: list[int] = Field(description="Ids of pieces that are the very same item")


class SharedPieces(BaseModel):
    groups: list[SameItems] = Field(description="Only groups of two or more pieces")


def group_prompt(pieces: list[InspirationPiece]) -> str:
    return (
        "These pieces come from different outfit photos. Group the ones that are the very "
        "same item: same kind, colour, material, fit and signature, and the same brand "
        "(a piece with a visible brand or logo is never the same as one without). "
        "Typical shared pieces are plain basics (a plain white tee, plain black socks). "
        "A merely similar piece is not the same: a cream knit is not a white "
        "jersey, slim jeans are not straight jeans. Leave out pieces that have no twin.\n\n"
        + "\n".join(piece_line(piece) for piece in pieces)
    )


def same_kind(pieces: list[InspirationPiece]) -> bool:
    """One category and one brand (a branded piece is never the same as an unbranded one)."""
    brands = {piece.brand_guess.strip().casefold() for piece in pieces}
    return len({piece.category for piece in pieces}) == 1 and len(brands) == 1


def merge(session: Session, base: InspirationPiece, piece: InspirationPiece) -> None:
    """Point ``piece`` to ``base`` and move its offers there (not committed)."""
    known = {product.url for product in base.products}
    for product in list(piece.products):
        piece.products.remove(product)
        if product.url in known:
            session.delete(product)  # the base already offers this page
        else:
            base.products.append(product)
            known.add(product.url)
    base.rejected_urls = "\n".join(dict.fromkeys([*base.rejected, *piece.rejected]))
    base.sources_checked = base.sources_checked or piece.sources_checked
    piece.same_as_id = base.id
    session.add_all([base, piece])


def link_shared_pieces(session: Session, ai: AI) -> list[list[InspirationPiece]]:
    """Find identical pieces across looks and share their offers; return the groups."""
    pieces = known_pieces(session)
    if len(pieces) < 2:
        return []
    by_id = {piece.id: piece for piece in pieces}
    result = ai.extract(SharedPieces, group_prompt(pieces), effort="medium")
    groups, used = [], set()
    for group in result.groups:
        members = [by_id[i] for i in dict.fromkeys(group.ids) if i in by_id and i not in used]
        if len({m.inspiration_id for m in members}) < 2 or not same_kind(members):
            continue  # same look twice, or different kinds or brands: not a shared piece
        members.sort(key=lambda m: (-len(m.products), m.id))
        for piece in members[1:]:
            merge(session, members[0], piece)
        used.update(m.id for m in members)
        groups.append(members)
    session.commit()
    session.expire_all()
    return groups
