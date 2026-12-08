"""The buy list: for every piece of every look, the one offer worth buying.

An offer's rank weighs more than its price: a genuine discount, a price read from the
shop page and the owner's size confirmed in stock all make it more attractive; an
unknown size or an unconfirmed price makes it less so. Pieces worn in several looks
(shared pieces) appear once.
"""

from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlparse

from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from wardrobe.models import (
    Category,
    Decision,
    Inspiration,
    InspirationPiece,
    Match,
    Product,
)

# Multipliers on the price (lower ranks better).
SIZE_UNKNOWN = 1.25  # might not come in the owner's size
UNCONFIRMED = 1.10  # price not read from the shop page
REAL_DEAL = 0.90  # cheaper than the 30-day lowest
ORIGINAL = 0.95  # the very item in the photo


def rank(product: Product) -> float:
    """How good an offer is to buy: its price adjusted for how sure and how good a deal
    it is (lower is better); offers that cannot be bought rank last."""
    if not product.buyable or product.local_total is None:
        return float("inf")
    factor = 1.0
    if product.in_my_size is None and product.size_matters:
        factor *= SIZE_UNKNOWN
    if not product.verified:
        factor *= UNCONFIRMED
    if product.promo == "real":
        factor *= REAL_DEAL
    if product.match == Match.EXACT:
        factor *= ORIGINAL
    return product.local_total * factor


def best_offer(piece: InspirationPiece) -> Product | None:
    """The offer to buy for this piece, or None when nothing buyable was found."""
    offers = [p for p in piece.offers() if p.buyable]
    return min(offers, key=rank) if offers else None


@dataclass
class BuyRow:
    """One piece on the buy list (shared pieces: once, with every look wearing it)."""

    piece: InspirationPiece  # the base piece (it holds the offers and the decision)
    looks: list[Inspiration] = field(default_factory=list)
    best: Product | None = None
    offers: int = 0

    @property
    def decision(self) -> Decision:
        return self.piece.decision


def all_pieces(session: Session) -> list[InspirationPiece]:
    query = (
        select(InspirationPiece)
        .options(
            selectinload(InspirationPiece.products),
            selectinload(InspirationPiece.inspiration),
        )
        .order_by(col(InspirationPiece.inspiration_id).desc(), col(InspirationPiece.id))
    )
    return list(session.exec(query))


def buy_rows(session: Session) -> list[BuyRow]:
    """Every searched piece with its best offer, newest looks first."""
    rows: dict[int, BuyRow] = {}
    for piece in all_pieces(session):
        base = piece.base
        row = rows.get(base.id)
        if row is None:
            offers = [p for p in base.products if not p.photo_rejection]
            row = rows[base.id] = BuyRow(base, best=best_offer(base), offers=len(offers))
        if piece.inspiration not in row.looks:
            row.looks.append(piece.inspiration)
    return list(rows.values())


def unfound(session: Session) -> list[BuyRow]:
    """Searched pieces without a single offer (candidates for a deeper search)."""
    return [
        row
        for row in buy_rows(session)
        if row.piece.searched and not row.offers and row.decision != Decision.SKIP
    ]


GROUPS = {
    "look": lambda row: (row.looks[0].id, row.looks[0].title or f"Look #{row.looks[0].id}"),
    "category": lambda row: (list(Category).index(row.piece.category), row.piece.category.value),
}
DECISION_FILTERS = {
    "open": (Decision.NONE, Decision.WANT),
    "want": (Decision.WANT,),
    "bought": (Decision.BOUGHT,),
    "skip": (Decision.SKIP,),
    "all": tuple(Decision),
}


def grouped(rows: list[BuyRow], by: str) -> list[tuple[str, list[BuyRow]]]:
    """Rows grouped by look or by category, in a stable order."""
    key = GROUPS.get(by, GROUPS["look"])
    groups: dict[tuple, list[BuyRow]] = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    order = sorted(groups, key=lambda k: -k[0]) if by != "category" else sorted(groups)
    return [(k[1], groups[k]) for k in order]


def total(rows: list[BuyRow]) -> float:
    return round(sum(row.best.local_total for row in rows if row.best), 2)


def piece_by_id(session: Session, piece_id: int) -> InspirationPiece | None:
    piece = session.get(InspirationPiece, piece_id)
    return piece.base if piece else None


def domain(url: str) -> str:
    """A shop's web address without "www.", e.g. "zalando.pl" (one shop, many names)."""
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.")


def blocked_shops(session: Session) -> list[tuple[str, str, int]]:
    """Shops that block automatic price checks: (domain, name, tracked offers), most first."""
    names: dict[str, Counter] = {}
    query = select(Product).where(col(Product.tracked), Product.photo_rejection == "")
    for product in session.exec(query):
        if product.blocked:
            names.setdefault(domain(product.url), Counter())[
                product.shop or domain(product.url)
            ] += 1
    found = [(d, c.most_common(1)[0][0], sum(c.values())) for d, c in names.items()]
    return sorted(found, key=lambda shop: -shop[2])
