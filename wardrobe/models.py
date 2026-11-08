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


def split_csv(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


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
    estimated_value: float | None = None  # current resale value estimate
    valuation_note: str = ""
    valued_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)

    @property
    def tag_list(self) -> list[str]:
        return split_csv(self.tags)

    def wear(self) -> None:
        self.times_worn += 1
        self.last_worn = date.today()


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
        return split_csv(self.style_tags)


class PieceBase(FormModel):
    """A piece seen in an inspiration. Descriptions double as AI extraction guidance."""

    category: Category = Category.OTHER
    name: str = Field(description="Specific product name a shop would use")
    color: str = ""
    material: str = Field(default="", description="Best guess, empty if unclear")
    fit: str = Field(default="", description="e.g. oversized, slim, wide-leg, relaxed")
    details: str = Field(default="", description="Logos, stitching, sole, texture…")
    brand_guess: str = Field(default="", description="Brand/model only if recognisable")
    search_query: str = Field(default="", description="English shopping search query")
    search_query_local: str = Field(
        default="", description="Same shopping query in the requested local language"
    )


class InspirationPiece(PieceBase, table=True):
    """One garment, shoe or accessory identified in an inspiration photo."""

    id: int | None = Field(default=None, primary_key=True)
    inspiration_id: int = Field(foreign_key="inspiration.id", index=True, ondelete="CASCADE")
    crop: str | None = None  # media path of the piece cut out of the photo

    inspiration: Inspiration = Relationship(back_populates="pieces")


class Product(SQLModel, table=True):
    """A specific product in a specific shop, usually tracked for price changes."""

    id: int | None = Field(default=None, primary_key=True)
    url: str = Field(unique=True)
    title: str = ""
    shop: str = ""
    image_url: str = ""
    currency: str = ""
    price: float | None = None
    regular_price: float | None = None  # pre-sale price, when the shop shows one
    lowest_price: float | None = None  # lowest price ever seen
    highest_price: float | None = None  # highest price ever seen
    tracked: bool = True
    piece_id: int | None = Field(
        default=None, foreign_key="inspirationpiece.id", index=True, ondelete="SET NULL"
    )
    last_checked: datetime | None = None
    last_error: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    history: list["PricePoint"] = Relationship(
        back_populates="product",
        cascade_delete=True,
        sa_relationship_kwargs={"order_by": "PricePoint.checked_at"},
    )

    @property
    def discount_percent(self) -> int:
        """Discount against the shop's regular price, or against the highest price seen."""
        reference = self.regular_price or self.highest_price
        if not self.price or not reference or self.price >= reference:
            return 0
        return round(100 * (1 - self.price / reference))

    def sparkline(self, width: int = 300, height: int = 80) -> str:
        """SVG polyline points for the price history ("" with fewer than two points)."""
        prices = [point.price for point in self.history]
        if len(prices) < 2:
            return ""
        low, span = min(prices), (max(prices) - min(prices)) or 1
        step = width / (len(prices) - 1)
        usable = height - 10
        return " ".join(
            f"{i * step:.1f},{height - 5 - (price - low) * usable / span:.1f}"
            for i, price in enumerate(prices)
        )


class PricePoint(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="product.id", index=True, ondelete="CASCADE")
    price: float
    regular_price: float | None = None
    currency: str = ""
    checked_at: datetime = Field(default_factory=utcnow)

    product: Product = Relationship(back_populates="history")


class OutfitItem(SQLModel, table=True):
    outfit_id: int = Field(foreign_key="outfit.id", primary_key=True, ondelete="CASCADE")
    item_id: int = Field(foreign_key="item.id", primary_key=True, ondelete="CASCADE")


class OutfitSource(StrEnum):
    MANUAL = "manual"
    RULES = "rules"
    AI = "ai"
    INSPIRATION = "inspiration"


class Outfit(SQLModel, table=True):
    """A combination of owned items worn together."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = ""
    occasion: str = ""
    notes: str = ""  # e.g. why it works
    rating: int | None = None  # 1-5, the owner's verdict
    source: OutfitSource = OutfitSource.MANUAL
    inspiration_id: int | None = Field(
        default=None, foreign_key="inspiration.id", ondelete="SET NULL"
    )
    times_worn: int = 0
    created_at: datetime = Field(default_factory=utcnow)

    items: list[Item] = Relationship(link_model=OutfitItem)

    def wear(self) -> None:
        self.times_worn += 1
        for item in self.items:
            item.wear()


class LookPhotoItem(SQLModel, table=True):
    look_id: int = Field(foreign_key="lookphoto.id", primary_key=True, ondelete="CASCADE")
    item_id: int = Field(foreign_key="item.id", primary_key=True, ondelete="CASCADE")


class LookPhoto(SQLModel, table=True):
    """A photo of the owner wearing an outfit."""

    id: int | None = Field(default=None, primary_key=True)
    photo: str
    taken_on: date = Field(default_factory=date.today)
    outfit_id: int | None = Field(default=None, foreign_key="outfit.id", ondelete="SET NULL")
    notes: str = ""
    rating: int | None = None
    ai_feedback: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    items: list[Item] = Relationship(link_model=LookPhotoItem)
    outfit: Outfit | None = Relationship()


class ListingStatus(StrEnum):
    DRAFT = "draft"
    POSTED = "posted"
    SOLD = "sold"
    WITHDRAWN = "withdrawn"


class ListingBase(FormModel):
    platform: str = ""  # marketplace name, e.g. "Vinted"
    title: str = ""
    description: str = ""
    price: float | None = Field(default=None, ge=0)
    url: str = ""  # the live offer, once posted


class Listing(ListingBase, table=True):
    """An offer to sell an owned item on a marketplace."""

    id: int | None = Field(default=None, primary_key=True)
    item_id: int = Field(foreign_key="item.id", index=True, ondelete="CASCADE")
    status: ListingStatus = ListingStatus.DRAFT
    currency: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    item: Item = Relationship()

    def set_status(self, status: ListingStatus) -> None:
        """Change the listing status and keep the item's status in step with it."""
        previous, self.status = self.status, status
        if status == ListingStatus.POSTED:
            self.item.status = ItemStatus.LISTED
        elif status == ListingStatus.SOLD:
            self.item.status = ItemStatus.SOLD
        elif previous in (ListingStatus.POSTED, ListingStatus.SOLD):
            self.item.status = ItemStatus.OWNED  # this listing no longer holds the item


class Conversation(SQLModel, table=True):
    """A chat with the AI stylist."""

    id: int | None = Field(default=None, primary_key=True)
    title: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    messages: list["ChatMessage"] = Relationship(
        back_populates="conversation",
        cascade_delete=True,
        sa_relationship_kwargs={"order_by": "ChatMessage.id"},
    )


class ChatMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="conversation.id", index=True, ondelete="CASCADE")
    role: str  # "user" or "assistant"
    content: str
    created_at: datetime = Field(default_factory=utcnow)

    conversation: Conversation = Relationship(back_populates="messages")
