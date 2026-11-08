"""Database tables and shared vocabularies."""

from datetime import date, datetime
from enum import StrEnum

from pydantic import field_validator
from sqlmodel import Field, SQLModel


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


class ItemBase(SQLModel):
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

    @field_validator("purchase_price", "purchase_date", mode="before")
    @classmethod
    def blank_is_none(cls, value):
        """HTML forms submit empty inputs as ""; treat that as "not set"."""
        return None if value == "" else value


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
