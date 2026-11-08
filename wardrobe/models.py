"""Database tables and shared vocabularies."""

from datetime import date, datetime
from enum import StrEnum

from pydantic import model_validator
from sqlmodel import Field, Relationship, SQLModel


class Category(StrEnum):
    TOP = "top"
    BOTTOM = "bottom"
    OUTERWEAR = "outerwear"
    SHOES = "shoes"
    HEADWEAR = "headwear"
    ACCESSORY = "accessory"
    BAG = "bag"
    OTHER = "other"


class Formality(StrEnum):
    SPORT = "sport"
    CASUAL = "casual"
    SMART_CASUAL = "smart-casual"
    FORMAL = "formal"


class Season(StrEnum):
    ALL = "all"
    SPRING_SUMMER = "spring-summer"
    AUTUMN_WINTER = "autumn-winter"


class Condition(StrEnum):
    NEW = "new"
    LIKE_NEW = "like-new"
    GOOD = "good"
    FAIR = "fair"
    WORN = "worn"


class ItemStatus(StrEnum):
    OWNED = "owned"
    LISTED = "listed"  # offered for sale
    SOLD = "sold"
    GONE = "gone"  # donated / thrown away


def utcnow() -> datetime:
    return datetime.now().astimezone()


class FormModel(SQLModel):
    """Base for models filled from HTML forms.

    Browsers submit empty inputs as ""; for every field whose default is ``None`` an
    empty string means "not set".
    """

    @model_validator(mode="before")
    @classmethod
    def blank_is_none(cls, data):
        if isinstance(data, dict):
            fields = cls.model_fields
            return {
                key: None
                if value == "" and key in fields and fields[key].default is None
                else value
                for key, value in data.items()
            }
        return data


class ItemBase(FormModel):
    name: str
    category: Category = Category.OTHER
    subcategory: str = ""  # e.g. "t-shirt", "sneakers", "baseball cap"
    color: str = ""
    brand: str = ""
    size: str = ""
    material: str = ""
    pattern: str = ""
    formality: Formality = Formality.CASUAL
    season: Season = Season.ALL
    condition: Condition = Condition.GOOD
    status: ItemStatus = ItemStatus.OWNED
    tags: str = ""  # comma separated
    notes: str = ""
    purchase_price: float | None = Field(default=None, ge=0)
    purchase_date: date | None = None


class Item(ItemBase, table=True):
    """A piece of clothing, pair of shoes or accessory the owner has."""

    id: int | None = Field(default=None, primary_key=True)
    photo: str | None = None  # path relative to the media directory
    times_worn: int = 0
    last_worn: date | None = None
    created_at: datetime = Field(default_factory=utcnow)

    @property
    def tag_list(self) -> list[str]:
        return [t.strip() for t in self.tags.split(",") if t.strip()]


class Inspiration(SQLModel, table=True):
    """A photo of a look the owner would like to recreate."""

    id: int | None = Field(default=None, primary_key=True)
    photo: str
    title: str = ""
    source: str = ""  # where it came from: URL, account name…
    notes: str = ""
    summary: str = ""  # AI description of the overall look
    style_tags: str = ""  # comma separated
    created_at: datetime = Field(default_factory=utcnow)

    pieces: list["InspirationPiece"] = Relationship(
        back_populates="inspiration", cascade_delete=True
    )

    @property
    def style_tag_list(self) -> list[str]:
        return [t.strip() for t in self.style_tags.split(",") if t.strip()]


class PieceBase(FormModel):
    category: Category = Category.OTHER
    name: str  # how a shop would title it, e.g. "Navy NY Yankees baseball cap"
    color: str = ""
    material: str = ""
    fit: str = ""
    details: str = ""
    brand_guess: str = ""
    search_query: str = ""  # English shopping query
    search_query_local: str = ""  # query in the configured language


class InspirationPiece(PieceBase, table=True):
    """One garment, shoe or accessory identified in an inspiration photo."""

    id: int | None = Field(default=None, primary_key=True)
    inspiration_id: int = Field(foreign_key="inspiration.id", index=True, ondelete="CASCADE")
    crop: str | None = None  # media path of the piece cut out of the photo

    inspiration: Inspiration = Relationship(back_populates="pieces")
