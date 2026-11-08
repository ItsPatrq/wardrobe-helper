"""Breaking an inspiration photo down into identifiable, shoppable pieces."""

from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import Session

from wardrobe.ai import AI, NOT_CONFIGURED, run_ai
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


def instructions() -> str:
    s = get_settings()
    return (
        "Break this outfit photo down into its individual pieces (headwear, tops, "
        "outerwear, bottoms, shoes, bags, jewellery and other accessories). Ignore the "
        "phone, the background and app interface elements. For each piece give a precise "
        "product-style name, colour, material, fit and details, a brand only if it is "
        f"recognisable, and shopping search queries in English and in language "
        f"'{s.language}' suitable for shops in country '{s.country}'. Provide a bounding "
        "box when the piece is visible."
    )


def crop_piece(image: Image.Image, box: Box | None) -> str | None:
    if box is None or box.right <= box.left or box.bottom <= box.top:
        return None
    w, h = image.size
    pad_x, pad_y = (box.right - box.left) * 0.08, (box.bottom - box.top) * 0.08
    area = (
        int(max(0, box.left - pad_x) * w),
        int(max(0, box.top - pad_y) * h),
        int(min(1, box.right + pad_x) * w),
        int(min(1, box.bottom + pad_y) * h),
    )
    return store_image(image.crop(area), "pieces")


def analyze(session: Session, inspiration: Inspiration, ai: AI) -> None:
    """Replace the inspiration's pieces with a fresh AI breakdown."""
    analysis = ai.extract(
        LookAnalysis, instructions(), images=[media_file(inspiration.photo)], system=SYSTEM
    )
    old_crops = [piece.crop for piece in inspiration.pieces]
    with Image.open(media_file(inspiration.photo)) as photo:
        image = photo.convert("RGB")
    inspiration.pieces = [
        InspirationPiece(
            **detected.model_dump(exclude={"box"}), crop=crop_piece(image, detected.box)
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


def analysis_error(session: Session, inspiration: Inspiration) -> str | None:
    """Analyse with AI when configured; return a message to show if it failed."""
    _, error = run_ai(lambda ai: analyze(session, inspiration, ai))
    return None if error == NOT_CONFIGURED else error or None


def add_inspiration(
    session: Session, photo: str, source: str = "", notes: str = "", analyse: bool = True
) -> tuple[Inspiration, str | None]:
    """Save a new inspiration (photo already stored) and optionally analyse it."""
    inspiration = Inspiration(photo=photo, source=source, notes=notes)
    session.add(inspiration)
    session.commit()
    return inspiration, analysis_error(session, inspiration) if analyse else None
