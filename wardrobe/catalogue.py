"""Plain-text descriptions of the owner's data, used as context for AI prompts.

User-entered text is placed inside XML-like tags so the model treats it as data.
"""

from collections.abc import Sequence

from sqlmodel import Session, col, select

from wardrobe.config import get_settings
from wardrobe.models import Inspiration, Item, ItemStatus


def owned_items(session: Session) -> list[Item]:
    return list(session.exec(select(Item).where(Item.status == ItemStatus.OWNED)).all())


def items_by_ids(session: Session, ids: list[int]) -> list[Item]:
    """Items with the given ids, in the given order, without duplicates."""
    found = {i.id: i for i in session.exec(select(Item).where(col(Item.id).in_(ids))).all()}
    return [found[i] for i in dict.fromkeys(ids) if i in found]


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
    lines = "\n".join(item_line(i) for i in items) or "(empty)"
    return f"<wardrobe>\n{lines}\n</wardrobe>"


def inspirations_block(session: Session, limit: int = 15) -> str:
    looks = session.exec(
        select(Inspiration)
        .where(Inspiration.summary != "")
        .order_by(col(Inspiration.created_at).desc())
        .limit(limit)
    ).all()
    lines = "\n".join(f"- {look.title}: {look.summary}" for look in looks) or "(none yet)"
    return f"<admired_looks>\n{lines}\n</admired_looks>"


def owner_block() -> str:
    s = get_settings()
    return (
        f"<owner>\nname: {s.owner_name}\nsizes: {s.owner_sizes}\n"
        f"style notes: {s.owner_style_notes}\ncountry: {s.country}, currency: {s.currency}\n"
        "</owner>"
    )
