"""The buy list: for every piece of every look, the one offer worth buying.

An offer's rank weighs more than its price: a genuine discount, a price read from the
shop page and the owner's size confirmed in stock all make it more attractive; an
unknown size or an unconfirmed price makes it less so. Pieces worn in several looks
(shared pieces) appear once.
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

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
from wardrobe.pricing import shop_name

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
    """The offer to buy for this piece: the one the owner picked, else the best ranked;
    None when nothing buyable was found."""
    offers = [p for p in piece.offers() if p.buyable]
    picked = next((p for p in offers if p.id == piece.base.chosen_id), None)
    return picked or (min(offers, key=rank) if offers else None)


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

    @property
    def ready(self) -> bool:
        """Safe to order now: the owner's size (where it matters) and the price are confirmed,
        a second-hand one within the last days."""
        best = self.best
        if best is None or not best.verified or best.may_be_gone:
            return False
        return bool(best.in_my_size or not best.size_matters)

    @property
    def deal(self) -> bool:
        """The offer to buy is genuinely cheaper than usual, and not in doubt over the size."""
        best = self.best
        return bool(best and best.promo == "real" and (best.in_my_size or not best.size_matters))


def all_pieces(session: Session) -> list[InspirationPiece]:
    query = (
        select(InspirationPiece)
        .options(
            selectinload(InspirationPiece.products).selectinload(Product.history),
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
            row = rows[base.id] = BuyRow(base, best=best_offer(base), offers=len(base.offers()))
        if piece.inspiration not in row.looks:
            row.looks.append(piece.inspiration)
    return list(rows.values())


def row_of(session: Session, piece: InspirationPiece) -> BuyRow:
    """One piece's row, as ``buy_rows`` would build it."""
    base = piece.base
    query = select(InspirationPiece).where(InspirationPiece.same_as_id == base.id)
    looks = [base.inspiration]
    for shared in session.exec(query.order_by(col(InspirationPiece.inspiration_id).desc())):
        if shared.inspiration not in looks:
            looks.append(shared.inspiration)
    return BuyRow(base, looks, best_offer(base), len(base.offers()))


def unfound(rows: list[BuyRow]) -> list[BuyRow]:
    """Searched pieces nothing can be bought for: no offer at all, or none in the owner's
    size and section (candidates for a deeper search)."""
    return [
        row for row in rows if row.piece.searched and not row.best and row.decision in UNDECIDED
    ]


GROUPS = {
    "look": lambda row: (row.looks[0].id, row.looks[0].title or f"Look #{row.looks[0].id}"),
    "category": lambda row: (list(Category).index(row.piece.category), row.piece.category.value),
    "shop": lambda row: (0, shop_label(row.best) if row.best else NO_OFFER),
}
OTHER_SHOPS = "Other shops"  # those with one piece each
NO_OFFER = "No offer left"
UNDECIDED = (Decision.NONE, Decision.WANT)
DECISION_FILTERS = {
    "open": (Decision.NONE,),
    "want": (Decision.WANT,),
    "bought": (Decision.BOUGHT,),
    "skip": (Decision.SKIP,),
}


def shown_in(rows: list[BuyRow], show: str, size: bool = False, deal: bool = False) -> list[BuyRow]:
    """The rows of one tab. Undecided pieces are listed only when there is something to
    decide on, an offer that can be bought; the others are under "not found yet".
    ``size``: only those with an offer confirmed in the owner's size; ``deal``: only those
    with a genuine discount."""
    wanted = DECISION_FILTERS.get(show, DECISION_FILTERS["open"])
    return [
        row
        for row in rows
        if row.decision in wanted
        and (row.best or row.decision != Decision.NONE)
        and (not size or (row.best and row.best.in_my_size))
        and (not deal or row.deal)
    ]


def summary(rows: list[BuyRow], size: bool = False, deal: bool = False) -> dict:
    """Tab counts, for what is shown; and what all pieces marked "want" cost."""
    want = shown_in(rows, "want")
    ready = sum(row.ready for row in want)
    return {
        "counts": {name: len(shown_in(rows, name, size, deal)) for name in DECISION_FILTERS},
        "want_total": total(want),
        "want": len(want),
        "want_ready": ready,
        "want_check": len(want) - ready,
        "want_gone": sum(bool(row.best and row.best.may_be_gone) for row in want),
        "want_delivery": any(row.best and row.best.shipping_cost is None for row in want),
        "unfound": len(unfound(rows)),
    }


def to_decide(
    rows: list[BuyRow],
    category: str = "",
    size: bool = False,
    max_price: float | None = None,
    look: int | None = None,
    deal: bool = False,
    only: set[int] | None = None,
) -> list[BuyRow]:
    """The queue of decide mode: what can be ordered with the least doubt comes first
    (size and price confirmed, then the price only), newest looks first within that.
    ``only``: the ids of the pieces to choose from."""
    chosen = [
        row
        for row in shown_in(rows, "open", size, deal)
        if (not category or row.piece.category == category)
        and (max_price is None or row.best.local_total <= max_price)
        and (look is None or look in [i.id for i in row.looks])
        and (only is None or row.piece.id in only)
    ]
    return sorted(chosen, key=lambda r: 0 if r.ready else 1 if r.best.verified else 2)


def shop_label(product: Product) -> str:
    """The shop as one goes there: without the seller a marketplace offer names, and the
    same for "Ceneo" and "ceneo.pl"."""
    name = product.shop.split(" (")[0].strip() or shop_name(product.url)
    name = re.sub(r"\.(pl|com|net|eu)$", "", name, flags=re.I)
    return name[:1].upper() + name[1:]


def grouped(rows: list[BuyRow], by: str) -> list[tuple[str, list[BuyRow]]]:
    """Rows grouped by look or by category, in a stable order, or by shop: most pieces
    first, and in a shop what can be ordered right now, then the cheapest."""
    key = GROUPS.get(by, GROUPS["look"])
    groups: dict[tuple, list[BuyRow]] = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    if by == "shop":
        singles = [k for k in groups if len(groups[k]) == 1 and k[1] != NO_OFFER]
        if len(singles) > 2:  # a heading each would be longer than the list
            groups[(0, OTHER_SHOPS)] = [groups.pop(k)[0] for k in singles]
        for members in groups.values():
            members.sort(key=lambda r: (not r.ready, r.best.local_total if r.best else 0))
        last = {OTHER_SHOPS: 1, NO_OFFER: 2}
        order = sorted(groups, key=lambda k: (last.get(k[1], 0), -len(groups[k]), k[1]))
    elif by == "category":
        order = sorted(groups)
    else:
        order = sorted(groups, key=lambda k: -k[0])
    return [(k[1], groups[k]) for k in order]


def total(rows: list[BuyRow]) -> float:
    return round(sum(row.best.local_total for row in rows if row.best), 2)


def blocked_shops(products: Iterable[Product]) -> list[tuple[str, str, int]]:
    """Shops that block automatic price checks: (domain, name, tracked offers), most first."""
    names: dict[str, Counter] = {}
    for product in products:
        if product.tracked and not product.photo_rejection and product.blocked:
            domain = shop_name(product.url)
            names.setdefault(domain, Counter())[product.shop or domain] += 1
    found = [(d, c.most_common(1)[0][0], sum(c.values())) for d, c in names.items()]
    return sorted(found, key=lambda shop: -shop[2])
