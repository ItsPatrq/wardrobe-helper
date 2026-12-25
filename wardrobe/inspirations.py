"""Breaking an inspiration photo down into identifiable, shoppable pieces."""

from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from wardrobe.ai import AI
from wardrobe.config import get_settings
from wardrobe.models import Inspiration, InspirationPiece, PieceBase
from wardrobe.storage import delete_media, media_file, store_image


class Box(BaseModel):
    """Bounding box as fractions (0–1) of image width/height."""

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    right: float = Field(ge=0, le=1)
    bottom: float = Field(ge=0, le=1)


class DetectedPiece(PieceBase):
    box: Box | None = Field(description="Where the piece is in the photo, if visible")
    same_as: int | None = Field(
        default=None,
        description="Id of a known piece (from the list given) that is the very same item: "
        "same kind, colour, material, fit, signature and brand. null when anything differs",
    )


class LookAnalysis(BaseModel):
    title: str = Field(description="Short name for the look, e.g. 'Sporty casual'")
    summary: str = Field(description="2-3 sentences on why the outfit works")
    style_tags: list[str]
    pieces: list[DetectedPiece]


SYSTEM = (
    "You are a menswear stylist and product researcher. You identify every visible "
    "garment, pair of shoes and accessory in outfit photos precisely enough that "
    "someone can search for and buy the same or a very close item."
)


def known_pieces(
    session: Session, exclude_inspiration: int | None = None
) -> list[InspirationPiece]:
    """Pieces from other looks that new pieces may be the same as (shared, searched once)."""
    query = select(InspirationPiece).where(col(InspirationPiece.same_as_id).is_(None))
    if exclude_inspiration is not None:
        query = query.where(InspirationPiece.inspiration_id != exclude_inspiration)
    return list(session.exec(query.order_by(InspirationPiece.id)))


def piece_line(piece: InspirationPiece) -> str:
    facts = [piece.category.value, piece.color, piece.material, piece.fit, piece.brand_guess]
    line = f"#{piece.id} {piece.name} ({', '.join(f for f in facts if f)})"
    return line + (f"; signature: {piece.signature}" if piece.signature else "")


def instructions(notes: str = "", known: list[InspirationPiece] = ()) -> str:
    s = get_settings()
    context = (
        "\n\nNotes saved with the photo (the owner's notes or the post's author and "
        "caption, and what is said in its video; tagged accounts and creators often name "
        "the brands worn). Use them as hints only "
        f"when they match what you see:\n<notes>{notes}</notes>"
        if notes
        else ""
    )
    return (
        "Break this outfit photo down into its individual pieces (headwear, tops, "
        "outerwear, bottoms, shoes, bags, jewellery and other accessories). Ignore the "
        "phone, the background and app interface elements. For each piece give a precise "
        "product-style name, colour, material, fit and details, a brand only if it is "
        f"recognisable, and shopping search queries in English and in language "
        f"'{s.language}' suitable for shops in country '{s.country}'. Provide a bounding "
        "box when the piece is visible. List the other names shops use for it "
        "(search_terms), the trade words especially (crochet, pointelle, mesh, waffle…). "
        "Name its signature: the visible features that "
        "make it this piece and that any match must have (texture such as an open or "
        "crochet knit, pocket position, cut, prints); leave it empty for a plain basic."
        + context
        + (
            "\n\nPieces already in the owner's other looks. When a piece here is the very "
            "same item as one of them (same kind, colour, material, fit, signature and "
            "brand; a piece with a visible logo is never the same as one without), set "
            "same_as to its id so it is not searched twice; a merely similar piece is not "
            "the same:\n" + "\n".join(piece_line(p) for p in known)
            if known
            else ""
        )
    )


MIN_CROP = 200  # pixels: a ring or an earring needs its surroundings to be recognised


def crop_span(start: float, end: float, size: int) -> tuple[int, int]:
    """The pixels to cut along one side: the piece with a margin, at least ``MIN_CROP``."""
    margin = max((end - start) * 0.08 * size, (MIN_CROP - (end - start) * size) / 2)
    return int(max(0, start * size - margin)), int(min(size, end * size + margin))


def crop_piece(image: Image.Image, box: Box | None) -> str | None:
    if box is None or box.right <= box.left or box.bottom <= box.top:
        return None
    left, right = crop_span(box.left, box.right, image.width)
    top, bottom = crop_span(box.top, box.bottom, image.height)
    return store_image(image.crop((left, top, right, bottom)), "pieces")


def box_columns(box: Box | None) -> dict[str, float]:
    if box is None or box.right <= box.left or box.bottom <= box.top:
        return {}
    return {f"box_{side}": value for side, value in box.model_dump().items()}


def analyze(session: Session, inspiration: Inspiration, ai: AI) -> None:
    """Replace the inspiration's pieces with a fresh AI breakdown."""
    known = known_pieces(session, inspiration.id)
    analysis = ai.extract(
        LookAnalysis,
        instructions(inspiration.post_text, known),
        images=[media_file(inspiration.photo)],
        system=SYSTEM,
    )
    old_crops = [piece.crop for piece in inspiration.pieces]
    with Image.open(media_file(inspiration.photo)) as photo:
        image = photo.convert("RGB")
    known_by_id = {piece.id: piece for piece in known}

    def shared_with(detected: DetectedPiece) -> int | None:
        twin = known_by_id.get(detected.same_as)
        if twin is None or twin.category != detected.category:
            return None
        same_brand = twin.brand_guess.strip().casefold() == detected.brand_guess.strip().casefold()
        return twin.id if same_brand else None

    inspiration.pieces = [
        InspirationPiece(
            **detected.model_dump(exclude={"box", "same_as"}),
            crop=crop_piece(image, detected.box),
            **box_columns(detected.box),
            same_as_id=shared_with(detected),
        )
        for detected in analysis.pieces
    ]
    inspiration.title = inspiration.title or analysis.title
    inspiration.summary = analysis.summary
    inspiration.style_tags = ", ".join(analysis.style_tags)
    session.add(inspiration)
    session.commit()
    for crop in old_crops:
        delete_media(crop)


def add_inspiration(session: Session, photo: str, source: str = "", notes: str = "") -> Inspiration:
    """Save a new inspiration whose photo is already stored (see wardrobe.look to process it)."""
    inspiration = Inspiration(photo=photo, source=source, notes=notes)
    session.add(inspiration)
    session.commit()
    return inspiration
