"""Queries and plain-text descriptions of the owner's data, used by pages and AI prompts.

User-entered text is placed inside XML-like tags so the model treats it as data.
"""

from collections.abc import Iterable, Sequence

from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from wardrobe.config import get_settings
from wardrobe.models import Inspiration, Item, ItemStatus, LookPhoto, Outfit, Product


def owned_items(session: Session) -> list[Item]:
    return list(session.exec(select(Item).where(Item.status == ItemStatus.OWNED)).all())


def items_by_ids(session: Session, ids: list[int]) -> list[Item]:
    """Items with the given ids, in the given order, without duplicates."""
    found = {i.id: i for i in session.exec(select(Item).where(col(Item.id).in_(ids))).all()}
    return [found[i] for i in dict.fromkeys(ids) if i in found]


def current_deals(session: Session, limit: int | None = None) -> list[Product]:
    """Tracked products cheaper than their regular (or highest seen) price, best first.

    Mirrors ``Product.discount_percent`` in SQL so only the deals are loaded.
    """
    reference = func.coalesce(Product.regular_price, Product.highest_price)
    query = (
        select(Product)
        # 0.995: discounts that round to 0% are not deals
        .where(
            col(Product.tracked),
            Product.photo_rejection == "",
            col(Product.price) < reference * 0.995,
        )
        .order_by(Product.price / reference)
        .options(selectinload(Product.history))
        .limit(limit)
    )
    return list(session.exec(query).all())


def tagged(tag: str, lines: Iterable[str], empty: str = "(none)") -> str:
    body = "\n".join(lines) or empty
    return f"<{tag}>\n{body}\n</{tag}>"


def item_line(item: Item) -> str:
    kind = f"{item.category.value}{'/' + item.subcategory if item.subcategory else ''}"
    extras = ", ".join(
        f"{label}: {value}"
        for label, value in (
            ("colour", item.color), ("brand", item.brand), ("pattern", item.pattern),
            ("material", item.material),
        )
        if value
    )  # fmt: skip
    return (
        f"#{item.id} {item.name} — {kind}, {item.formality.value}, {item.season.value}"
        f"{', ' + extras if extras else ''}"
    )


def wardrobe_block(items: Sequence[Item]) -> str:
    return tagged("wardrobe", map(item_line, items), "(empty)")


def inspirations_block(session: Session, limit: int = 15) -> str:
    looks = session.exec(
        select(Inspiration).where(Inspiration.summary != "")
        .order_by(col(Inspiration.created_at).desc()).limit(limit)
    ).all()  # fmt: skip
    return tagged("admired_looks", (f"- {look.title}: {look.summary}" for look in looks))


def outfits_block(session: Session, limit: int = 20) -> str:
    outfits = session.exec(
        select(Outfit).options(selectinload(Outfit.items))
        .order_by(col(Outfit.created_at).desc()).limit(limit)
    ).all()  # fmt: skip
    return tagged("saved_outfits", (
        f"- {o.name or 'Outfit'}{f' ({o.rating}/5)' if o.rating else ''}: "
        + ", ".join(f"#{i.id} {i.name}" for i in o.items)
        for o in outfits
    ))  # fmt: skip


def looks_block(session: Session, limit: int = 5) -> str:
    looks = session.exec(
        select(LookPhoto).where(LookPhoto.ai_feedback != "")
        .order_by(col(LookPhoto.taken_on).desc()).limit(limit)
    ).all()  # fmt: skip
    return tagged(
        "recent_photo_feedback",
        (f"- {look.taken_on}: {look.ai_feedback.splitlines()[0]}" for look in looks),
    )


def deals_block(session: Session, limit: int = 10) -> str:
    return tagged("current_deals", (
        f"- {p.title} at {p.shop}: {p.price} {p.currency} (-{p.discount_percent}%)"
        for p in current_deals(session, limit)
    ))  # fmt: skip


def owner_block() -> str:
    from wardrobe.profile import load_summary

    s = get_settings()
    return tagged("owner", [
        f"name: {s.owner_name}", f"sizes: {s.owner_sizes}",
        f"style notes: {s.owner_style_notes}", f"country: {s.country}, currency: {s.currency}",
        *load_summary(),
    ])  # fmt: skip
