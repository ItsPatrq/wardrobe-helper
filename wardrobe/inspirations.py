"""Breaking an inspiration photo down into identifiable, shoppable pieces."""

from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import Session

from wardrobe.ai import AI
from wardrobe.config import get_settings
from wardrobe.models import Category, Inspiration, InspirationPiece
from wardrobe.storage import delete_media, media_file, store_image


class Box(BaseModel):
    """Bounding box as fractions (0–1) of image width/height."""

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    right: float = Field(ge=0, le=1)
    bottom: float = Field(ge=0, le=1)


class DetectedPiece(BaseModel):
    category: Category
    name: str = Field(description="Specific product name a shop would use")
    color: str
    material: str = Field(description="Best guess, empty if unclear")
    fit: str = Field(description="e.g. oversized, slim, wide-leg, relaxed")
    details: str = Field(description="Distinguishing details: logos, stitching, sole, texture")
    brand_guess: str = Field(description="Likely brand/model only if recognisable, else empty")
    search_query: str = Field(description="English shopping search query for this exact item")
    search_query_local: str = Field(description="Same query in the requested local language")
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


def crop_piece(photo: str, box: Box | None) -> str | None:
    if box is None or box.right <= box.left or box.bottom <= box.top:
        return None
    with Image.open(media_file(photo)) as image:
        w, h = image.size
        pad_x, pad_y = (box.right - box.left) * 0.08, (box.bottom - box.top) * 0.08
        area = (
            int(max(0, box.left - pad_x) * w),
            int(max(0, box.top - pad_y) * h),
            int(min(1, box.right + pad_x) * w),
            int(min(1, box.bottom + pad_y) * h),
        )
        return store_image(image.crop(area).convert("RGB"), "pieces")


def analyze(session: Session, inspiration: Inspiration, ai: AI) -> None:
    """Replace the inspiration's pieces with a fresh AI breakdown."""
    analysis = ai.extract(
        LookAnalysis, instructions(), images=[media_file(inspiration.photo)], system=SYSTEM
    )
    old_crops = [piece.crop for piece in inspiration.pieces]
    inspiration.pieces = [
        InspirationPiece(
            **detected.model_dump(exclude={"box"}),
            crop=crop_piece(inspiration.photo, detected.box),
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
