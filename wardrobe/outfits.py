"""Outfit logic: style rules, suggestions and visual previews."""

import io
import itertools
from collections.abc import Sequence
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from wardrobe.ai import AI
from wardrobe.config import get_settings
from wardrobe.matching import similar_items
from wardrobe.models import (
    Category,
    Formality,
    Inspiration,
    Item,
    ItemStatus,
    Outfit,
    OutfitSource,
    Season,
)
from wardrobe.storage import media_file, thumb_of

NEUTRALS = {
    "black", "white", "grey", "gray", "charcoal", "navy", "beige", "cream", "ecru",
    "off-white", "stone", "sand", "tan", "khaki", "brown", "camel", "olive", "denim",
    "indigo", "taupe", "ivory", "silver",
}  # fmt: skip
FORMALITY_ORDER = list(Formality)


@dataclass
class Verdict:
    score: int = 0
    notes: list[str] = field(default_factory=list)


def colour_family(item: Item) -> str:
    words = item.color.lower().replace("/", " ").split()
    return next((w for w in reversed(words) if w in NEUTRALS), words[-1] if words else "")


def assess(items: Sequence[Item]) -> Verdict:
    """Score an outfit with simple, explainable styling rules."""
    verdict = Verdict()
    categories = {item.category for item in items}
    for needed, label in ((Category.TOP, "a top"), (Category.BOTTOM, "bottoms"),
                          (Category.SHOES, "shoes")):  # fmt: skip
        if needed not in categories and not (
            needed == Category.TOP and Category.OUTERWEAR in categories
        ):
            verdict.score -= 3
            verdict.notes.append(f"Missing {label}.")

    accents = {colour_family(i) for i in items} - NEUTRALS - {""}
    if not accents:
        verdict.score += 2
        verdict.notes.append("All neutral colours: safe and easy to wear.")
    elif len(accents) == 1:
        verdict.score += 3
        verdict.notes.append(f"One accent colour ({accents.pop()}) on a neutral base: balanced.")
    elif len(accents) == 2:
        verdict.score += 1
        verdict.notes.append("Two accent colours: make sure they complement each other.")
    else:
        verdict.score -= 2
        verdict.notes.append("Three or more accent colours compete for attention.")

    levels = [FORMALITY_ORDER.index(i.formality) for i in items]
    if levels and max(levels) - min(levels) >= 2:
        verdict.score -= 2
        verdict.notes.append("Formality clash: mixes very casual and dressy pieces.")
    elif levels:
        verdict.score += 1

    seasons = {i.season for i in items} - {Season.ALL}
    if len(seasons) > 1:
        verdict.score -= 2
        verdict.notes.append("Mixes summer and winter pieces.")

    patterned = [i for i in items if i.pattern and i.pattern.lower() not in ("plain", "solid")]
    if len(patterned) > 1:
        verdict.score -= 1
        verdict.notes.append("More than one pattern: keep one statement piece.")
    return verdict


def owned_items(session: Session) -> list[Item]:
    return list(session.exec(select(Item).where(Item.status == ItemStatus.OWNED)).all())


def suggest(
    items: Sequence[Item],
    formality: Formality | None = None,
    season: Season | None = None,
    limit: int = 6,
) -> list[tuple[list[Item], Verdict]]:
    """Best-scoring top + bottom + shoes (+ outerwear in cold weather) combinations."""

    def fits(item: Item) -> bool:
        return (season is None or item.season in (Season.ALL, season)) and (
            formality is None
            or abs(FORMALITY_ORDER.index(item.formality) - FORMALITY_ORDER.index(formality)) <= 1
        )

    by_category: dict[Category, list[Item]] = {}
    for item in filter(fits, items):
        by_category.setdefault(item.category, []).append(item)
    slots = [by_category.get(c, []) for c in (Category.TOP, Category.BOTTOM, Category.SHOES)]
    if season == Season.AUTUMN_WINTER and by_category.get(Category.OUTERWEAR):
        slots.append(by_category[Category.OUTERWEAR])
    if not all(slots):
        return []
    scored = [(list(combo), assess(combo)) for combo in itertools.product(*slots)]
    scored.sort(key=lambda pair: -pair[1].score)
    # Prefer variety: don't repeat the same top in consecutive suggestions.
    picked, used_tops = [], set()
    for combo, verdict in scored:
        if combo[0].id in used_tops and len(used_tops) < len(slots[0]):
            continue
        used_tops.add(combo[0].id)
        picked.append((combo, verdict))
        if len(picked) == limit:
            break
    return picked


class OutfitIdea(BaseModel):
    name: str
    item_ids: list[int] = Field(description="ids of owned items, from the catalogue only")
    why: str = Field(description="One or two sentences on why it works")


class OutfitIdeas(BaseModel):
    outfits: list[OutfitIdea]


def catalogue_lines(items: Sequence[Item]) -> str:
    return "\n".join(
        f"#{i.id} {i.name} — {i.category.value}"
        f"{'/' + i.subcategory if i.subcategory else ''}, colour: {i.color or '?'}, "
        f"{i.formality.value}, {i.season.value}{', pattern: ' + i.pattern if i.pattern else ''}"
        for i in items
    )


def ai_suggest(session: Session, ai: AI, request: str) -> list[tuple[list[Item], str, str]]:
    """Ask the AI for outfits built only from owned items; returns (items, name, why)."""
    items = owned_items(session)
    by_id = {item.id: item for item in items}
    looks = session.exec(select(Inspiration).where(Inspiration.summary != "")).all()
    s = get_settings()
    prompt = (
        f"Wardrobe catalogue:\n{catalogue_lines(items)}\n\n"
        f"Looks the owner admires:\n"
        + "\n".join(f"- {look.title}: {look.summary}" for look in looks[:15])
        + f"\n\nOwner sizes/notes: {s.owner_sizes} {s.owner_style_notes}\n\n"
        f"Request: {request or 'versatile everyday outfits'}\n\n"
        "Suggest up to 4 complete outfits using only item ids from the catalogue."
    )
    ideas = ai.extract(
        OutfitIdeas,
        prompt,
        system="You are a friendly, practical menswear stylist.",
        effort="medium",
    )
    results = []
    for idea in ideas.outfits:
        chosen = [by_id[i] for i in dict.fromkeys(idea.item_ids) if i in by_id]
        if chosen:
            results.append((chosen, idea.name, idea.why))
    return results


def from_inspiration(session: Session, inspiration: Inspiration) -> Outfit:
    """Recreate an inspiration look with the closest owned item for each piece."""
    matches = similar_items(session, inspiration.pieces, limit=1)
    chosen = list({best[0].id: best[0] for best in matches if best}.values())
    outfit = Outfit(
        name=f"My take on {inspiration.title or 'an inspiration'}",
        source=OutfitSource.INSPIRATION,
        inspiration_id=inspiration.id,
        items=chosen,
        notes=f"Missing pieces: {sum(1 for best in matches if not best)}",
    )
    session.add(outfit)
    session.commit()
    return outfit


# --- Visual preview -------------------------------------------------------------

CANVAS = (600, 900)
# (left, top, width, height) boxes on a flat-lay canvas, arranged like a body.
LAYOUT = {
    Category.HEADWEAR: (225, 20, 150, 110),
    Category.OUTERWEAR: (40, 150, 250, 300),
    Category.TOP: (310, 150, 250, 300),
    Category.BOTTOM: (175, 470, 250, 280),
    Category.SHOES: (200, 770, 200, 110),
    Category.ACCESSORY: (450, 20, 130, 110),
    Category.BAG: (440, 500, 150, 150),
    Category.OTHER: (20, 500, 140, 140),
}


def preview_png(items: Sequence[Item]) -> bytes:
    """Flat-lay collage of the outfit's item photos, arranged head to toe."""
    canvas = Image.new("RGB", CANVAS, (245, 244, 242))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=16)
    categories = {i.category for i in items}
    taken: dict[Category, int] = {}
    for item in items:
        left, top, width, height = LAYOUT[item.category]
        if item.category == Category.TOP and Category.OUTERWEAR not in categories:
            left = (CANVAS[0] - width) // 2  # centre the top when there's no jacket
        offset = taken.get(item.category, 0)
        taken[item.category] = offset + 1
        box = (left + offset * 20, top + offset * 20, width, height)
        paste_item(canvas, draw, font, item, box)
    buffer = io.BytesIO()
    canvas.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def paste_item(canvas, draw, font, item: Item, box) -> None:
    left, top, width, height = box
    path = media_file(thumb_of(item.photo)) if item.photo else None
    if path and path.exists():
        with Image.open(path) as photo:
            fitted = ImageOps.contain(photo.convert("RGB"), (width, height))
        canvas.paste(
            fitted, (left + (width - fitted.width) // 2, top + (height - fitted.height) // 2)
        )
    else:
        draw.rounded_rectangle((left, top, left + width, top + height), 12, outline=(180, 175, 170))
        draw.multiline_text(
            (left + width / 2, top + height / 2), wrap(item.name, 18), fill=(80, 75, 70),
            font=font, anchor="mm", align="center",
        )  # fmt: skip


def wrap(text: str, width: int) -> str:
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + len(word) >= width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return "\n".join([*lines, line])
