"""Database tables and shared vocabularies."""

import re
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Optional

from pydantic import model_validator
from sqlmodel import Field, Relationship, SQLModel

from wardrobe.config import get_settings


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


# The order clothes are listed in: what an outfit is built from first.
WEAR_ORDER = (
    Category.TOP,
    Category.OUTERWEAR,
    Category.BOTTOM,
    Category.SHOES,
    Category.HEADWEAR,
    Category.BAG,
    Category.ACCESSORY,
    Category.OTHER,
)


class Worn(SQLModel):
    """How often something was worn: counted once a day, and the last count can be undone."""

    times_worn: int = 0
    last_worn: date | None = None
    worn_before: date | None = None  # ``last_worn`` before the latest count, for the undo

    @property
    def worn_today(self) -> bool:
        return self.last_worn == date.today()

    def count_wear(self, day: date | None = None) -> bool:
        """Whether it counted (not when that day was counted already)."""
        day = day or date.today()
        if self.last_worn == day:
            return False
        self.times_worn += 1
        if self.last_worn is None or day > self.last_worn:
            self.worn_before, self.last_worn = self.last_worn, day
        return True

    def uncount_today(self) -> None:
        if self.worn_today:
            self.times_worn -= 1
            self.last_worn, self.worn_before = self.worn_before, None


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


class Item(ItemBase, Worn, table=True):
    """A piece of clothing, pair of shoes or accessory the owner has."""

    id: int | None = Field(default=None, primary_key=True)
    photo: str | None = None  # path relative to the media directory
    estimated_value: float | None = None  # current resale value estimate
    valuation_note: str = ""
    valued_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    # Where it came from when added through shop the look ("Add to my wardrobe").
    piece_id: int | None = Field(
        default=None, foreign_key="inspirationpiece.id", index=True, ondelete="SET NULL"
    )
    product_id: int | None = Field(default=None, foreign_key="product.id", ondelete="SET NULL")

    piece: Optional["InspirationPiece"] = Relationship(back_populates="items")
    product: Optional["Product"] = Relationship()
    photo_hash: str | None = Field(default=None, index=True)  # of the file it was added from

    @property
    def tag_list(self) -> list[str]:
        return split_csv(self.tags)

    @property
    def short_name(self) -> str:
        """The last two words that name it: "cargo trousers" for "Brown wide-leg carpenter
        cargo trousers, stonewashed"."""
        name = re.split(r"[,(/]| with ", self.name)[0].split() or self.name.split()
        return " ".join(name[-2:])

    @property
    def search_text(self) -> str:
        """Everything the wardrobe search looks at."""
        words = (self.name, self.brand, self.color, self.tags, self.subcategory, self.category)
        return " ".join(words).casefold()

    @property
    def idle_days(self) -> int:
        """Days since it was last worn (or since it was added, when never worn)."""
        since = self.last_worn or self.created_at.date()
        return (date.today() - since).days


class ItemDraft(SQLModel, table=True):
    """A photo of something the owner has, not checked by them yet (see wardrobe.clothes).
    Not an ``Item``, so outfits, selling and the stylist never see it."""

    id: int | None = Field(default=None, primary_key=True)
    photo: str
    photo_hash: str | None = Field(default=None, index=True)
    name: str = ""
    category: Category | None = None
    size: str = ""
    subcategory: str = ""
    color: str = ""
    brand: str = ""
    material: str = ""
    pattern: str = ""
    formality: Formality = Formality.CASUAL
    season: Season = Season.ALL
    note: str = ""  # why the AI is unsure about the photo
    described: bool = False  # the AI has looked at it
    tried: bool = False  # the AI was asked about it, with or without an answer
    ticked: bool | None = None  # to be added or not, when the owner said so
    edited: str = ""  # fields the owner filled in, comma separated: the AI leaves them alone
    created_at: datetime = Field(default_factory=utcnow)

    @property
    def edited_fields(self) -> set[str]:
        return set(split_csv(self.edited))

    @property
    def ready(self) -> bool:
        return bool(self.name.strip() and self.category)

    @property
    def include(self) -> bool:
        """Ticked to be added: unless the AI had doubts the owner has not answered."""
        return self.ticked if self.ticked is not None else self.settled

    @property
    def settled(self) -> bool:
        return not self.note or bool(self.edited)

    @property
    def doubtful(self) -> bool:
        """Needs a look: something is missing, or the AI had doubts."""
        return not (self.ready and self.settled)


class Gender(StrEnum):
    """Which shop section an item is from (or the owner shops in)."""

    ANY = ""  # not stated
    MEN = "men"
    WOMEN = "women"
    UNISEX = "unisex"


class BodyProfile(SQLModel, table=True):
    """The owner's measurements and sizes (one row), used to pick sizes when shopping.

    Measurements are in centimetres (weight in kg); see wardrobe.profile for how to take
    each one. Empty means not measured yet.
    """

    id: int | None = Field(default=None, primary_key=True)
    height_cm: float | None = None
    weight_kg: float | None = None
    chest_cm: float | None = None
    waist_cm: float | None = None
    hips_cm: float | None = None
    neck_cm: float | None = None
    shoulder_cm: float | None = None
    sleeve_cm: float | None = None
    inseam_cm: float | None = None
    thigh_cm: float | None = None
    foot_length_cm: float | None = None
    head_cm: float | None = None
    shops_for: Gender = Gender.ANY  # the section the owner shops in (men's / women's)
    size_general: str = ""  # usual size, e.g. "S"
    size_general_alt: str = ""  # size that also fits, e.g. "M"
    size_trousers: str = ""  # e.g. "W34 L34"
    size_shoes_eu: str = ""  # e.g. "41"
    size_shoes_eu_alt: str = ""  # e.g. "41.5"
    size_shoes_us: str = ""  # e.g. "8"
    size_hat: str = ""  # e.g. "57 cm" or "7 1/8"
    fit_notes: str = ""
    favourite_shops: str = ""  # comma separated, searched first for alternatives
    muted_kinds: str = ""  # comma separated kinds of piece not to search (wardrobe.kinds)


class LookStatus(StrEnum):
    """Progress of shop the look (see wardrobe.look) for one inspiration."""

    IDLE = ""  # never processed (no AI configured, or added before shop the look)
    QUEUED = "queued"
    ANALYSING = "analysing"
    SHOPPING = "shopping"
    DONE = "done"
    FAILED = "failed"


WORKING = (LookStatus.QUEUED, LookStatus.ANALYSING, LookStatus.SHOPPING)


class Inspiration(SQLModel, table=True):
    """A photo of a look the owner would like to recreate."""

    id: int | None = Field(default=None, primary_key=True)
    photo: str
    title: str = ""
    source: str = ""  # where it came from: URL, account name…
    notes: str = ""
    summary: str = ""  # AI description of the overall look
    style_tags: str = ""  # comma separated
    video_url: str = ""  # the post's video, when the link was a reel
    transcript: str = ""  # what is said in the video (see wardrobe.transcribe)
    status: LookStatus = LookStatus.IDLE
    status_detail: str = ""  # progress or error message for the status
    created_at: datetime = Field(default_factory=utcnow)

    pieces: list["InspirationPiece"] = Relationship(
        back_populates="inspiration", cascade_delete=True
    )

    @property
    def post_text(self) -> str:
        """Caption or notes plus what is said in the video: hints for analysis and search."""
        said = f"Said in the video: {self.transcript}" if self.transcript else ""
        return "\n".join(part for part in (self.notes, said) if part)

    @property
    def style_tag_list(self) -> list[str]:
        return split_csv(self.style_tags)

    @property
    def unsearched(self) -> int:
        """Pieces nobody has searched shops for yet, without those the owner skipped."""
        return sum(
            not piece.searched and piece.base.decision != Decision.SKIP for piece in self.pieces
        )

    @property
    def distinct(self) -> list["InspirationPiece"]:
        """The pieces, those sharing their offers once."""
        return list({piece.base.id: piece for piece in self.pieces}.values())

    @property
    def to_deepen(self) -> list["InspirationPiece"]:
        """Pieces a thorough search could still help: not done yet, and not skipped or bought."""
        return [
            piece
            for piece in self.distinct
            if piece.base.searched_with != THOROUGH
            and piece.base.decision in (Decision.NONE, Decision.WANT)
        ]

    @property
    def is_working(self) -> bool:
        return self.status in WORKING

    @property
    def needs_shopping(self) -> bool:
        """Not broken down yet, or with pieces no shop was searched for."""
        return not self.is_working and (not self.pieces or self.unsearched > 0)


THOROUGH = "thorough"  # the name of the deeper search mode (see wardrobe.shopping)


class PieceBase(FormModel):
    """A piece seen in an inspiration. Descriptions double as AI extraction guidance."""

    category: Category = Category.OTHER
    name: str = Field(description="Specific product name a shop would use")
    color: str = ""
    material: str = Field(default="", description="Best guess, empty if unclear")
    fit: str = Field(default="", description="e.g. oversized, slim, wide-leg, relaxed")
    details: str = Field(default="", description="Logos, stitching, sole, texture…")
    signature: str = Field(
        default="",
        description="The 1-3 visible features that make this piece recognisable and that "
        "any match must have, e.g. 'open crochet knit with visible holes', 'cargo pockets "
        "low on the thigh'. Empty for a plain basic with nothing distinctive",
    )
    brand_guess: str = Field(default="", description="Brand/model only if recognisable")
    search_terms: str = Field(
        default="",
        description="4-8 other names shops use for this item, in English and the local "
        "language, separated by ' | ' (e.g. 'crochet tank top | mesh knit vest | "
        "ażurowy tank top')",
    )
    search_query: str = Field(default="", description="English shopping search query")
    search_query_local: str = Field(
        default="", description="Same shopping query in the requested local language"
    )


class Decision(StrEnum):
    """What the owner decided about buying a piece (kept on the shared base piece)."""

    NONE = ""  # undecided
    WANT = "want"  # on the buy list
    BOUGHT = "bought"
    SKIP = "skip"  # not interested


class InspirationPiece(PieceBase, table=True):
    """One garment, shoe or accessory identified in an inspiration photo."""

    id: int | None = Field(default=None, primary_key=True)
    inspiration_id: int = Field(foreign_key="inspiration.id", index=True, ondelete="CASCADE")
    crop: str | None = None  # media path of the piece cut out of the photo
    # Where the piece is in the photo, as fractions of its width and height (None: unknown).
    box_left: float | None = None
    box_top: float | None = None
    box_right: float | None = None
    box_bottom: float | None = None
    sources_checked: str = ""  # comma separated shops the last product search covered
    searched_with: str = ""  # mode of the last product search: "quick" or "thorough"
    rejected_urls: str = ""  # offers the owner turned down (one per line); never offered again
    decision: Decision = Decision.NONE  # buy list choice; read through ``base``
    chosen_id: int | None = None  # offer the owner picked over the one the app ranks best
    owned_item_id: int | None = None  # "I have this": the owner's own item; read via ``base``
    # A piece identical to one in another look reuses that piece's offers instead of being
    # searched again (a white tank top is searched once, however many looks wear it).
    same_as_id: int | None = Field(
        default=None, foreign_key="inspirationpiece.id", index=True, ondelete="SET NULL"
    )

    inspiration: Inspiration = Relationship(back_populates="pieces")
    same_as: Optional["InspirationPiece"] = Relationship(
        sa_relationship_kwargs={"remote_side": "InspirationPiece.id", "lazy": "joined"}
    )
    # Loaded cheapest first (unknown prices last), so offers() only has to filter.
    items: list[Item] = Relationship(back_populates="piece")  # owned versions of the piece
    owned_item: Optional["Item"] = Relationship(
        sa_relationship_kwargs={
            "primaryjoin": "foreign(InspirationPiece.owned_item_id) == Item.id",
            "viewonly": True,
        }
    )
    products: list["Product"] = Relationship(
        back_populates="piece",
        sa_relationship_kwargs={"order_by": lambda: [Product.price.is_(None), Product.price]},
    )

    def offers(self, *matches: str) -> list["Product"]:
        """Products of the given match kinds (all when none given), cheapest first.

        Sorted by price plus known delivery, foreign prices roughly converted. Offers known
        not to come in the owner's size, or without a usable price, follow the rest.
        """
        chosen = [
            p
            for p in self.base.products
            if not p.photo_rejection and (not matches or p.match in matches)
        ]
        buyable = sorted((p for p in chosen if p.buyable), key=lambda p: p.sort_price)
        return buyable + [p for p in chosen if p not in buyable]

    @property
    def base(self) -> "InspirationPiece":
        """The piece whose offers this one shows: itself, or the identical shared piece."""
        return self.same_as or self

    @property
    def yours(self) -> Item | None:
        """The owner's own version of the piece: said to be it, or added from it."""
        base = self.base
        if base.decision != Decision.BOUGHT:
            return None
        return base.owned_item or next(iter(base.items), None)

    @property
    def searched(self) -> bool:
        """Shops were searched for this piece (an empty search still counts)."""
        base = self.base
        return bool(base.products or base.sources_checked)

    def note_depth(self, mode_name: str) -> None:
        """Remember how deep it was searched; a quick search does not undo a thorough one."""
        if self.searched_with != THOROUGH:
            self.searched_with = mode_name

    @property
    def rejected(self) -> list[str]:
        return self.base.rejected_urls.split()

    @property
    def photo_rejected(self) -> list["Product"]:
        """Offers the photo check turned down (hidden from the offers, can be restored)."""
        return [p for p in self.base.products if p.photo_rejection]

    @property
    def originals(self) -> list["Product"]:
        """Offers of the very item in the photo (1:1), cheapest first."""
        return self.offers(Match.EXACT)

    @property
    def alternatives(self) -> list["Product"]:
        """Everything that is not the original: lookalikes, cheaper dupes, second-hand."""
        return self.offers(*ALTERNATIVE_MATCHES)

    @property
    def cheapest_original(self) -> "Product | None":
        return next((p for p in self.originals if p.buyable), None)

    @property
    def cheapest_alternative(self) -> "Product | None":
        return next((p for p in self.alternatives if p.buyable), None)

    @property
    def cheapest(self) -> "Product | None":
        return next((p for p in self.offers() if p.buyable), None)

    @property
    def cheapest_new(self) -> "Product | None":
        return next((p for p in self.offers(*NEW_MATCHES) if p.buyable), None)


# Rejection reason of offers the owner turned down (the photo check gives its own).
OWNER_REJECTED = "you: not like the photo"
OWNER_GONE = "you: gone from the shop"


class Match(StrEnum):
    """How a found product relates to the piece in the photo."""

    EXACT = "exact"  # the same item (brand and model identified)
    SIMILAR = "similar"  # a close alternative
    BUDGET = "budget"  # the cheapest acceptable lookalike
    SECOND_HAND = "second-hand"  # used / marketplace listing


SIZED_CATEGORIES = (Category.TOP, Category.BOTTOM, Category.OUTERWEAR, Category.SHOES)
BLOCKED_ERROR = re.compile(r"\b(401|403|429)\b|forbidden|blocks automatic", re.I)

SECOND_HAND_FRESH = timedelta(days=3)

NEW_MATCHES = (Match.EXACT, Match.SIMILAR, Match.BUDGET)
ALTERNATIVE_MATCHES = (Match.SIMILAR, Match.BUDGET, Match.SECOND_HAND)


class Product(SQLModel, table=True):
    """A specific product in a specific shop, usually tracked for price changes."""

    id: int | None = Field(default=None, primary_key=True)
    url: str = Field(index=True)  # one page can be offered for several looks' pieces
    title: str = ""
    shop: str = ""
    image_url: str = ""
    photo: str | None = None  # our own copy of that image (listings vanish, shops block it)
    currency: str = ""
    price: float | None = None
    regular_price: float | None = None  # pre-sale price, when the shop shows one
    lowest_30d: float | None = None  # shop-stated lowest price of the 30 days before a sale
    lowest_price: float | None = None  # lowest price ever seen
    highest_price: float | None = None  # highest price ever seen
    tracked: bool = True
    # Price checks stopped because the piece was bought (undoing that resumes them).
    paused_by_purchase: bool = False
    piece_id: int | None = Field(
        default=None, foreign_key="inspirationpiece.id", index=True, ondelete="SET NULL"
    )
    match: Match = Match.SIMILAR
    note: str = ""  # why it matches / what differs from the piece in the photo
    pack_size: int = Field(default=1, ge=1)  # items in the offer, e.g. 3 for a 3-pack
    in_my_size: bool | None = None  # owner's size in stock; None = unknown
    shipping_cost: float | None = (
        None  # delivery to the owner, in `currency`; 0 = free, None = unknown
    )
    gender: Gender = Gender.ANY  # men's / women's / unisex item, when known
    # Why the photo check turned the offer down; such offers are hidden (not deleted) so
    # the owner can see them and restore one.
    photo_rejection: str = ""
    verified: bool = False  # price read from the shop's own page on the last check
    last_checked: datetime | None = None
    last_error: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    history: list["PricePoint"] = Relationship(
        back_populates="product",
        cascade_delete=True,
        sa_relationship_kwargs={"order_by": "PricePoint.checked_at"},
    )
    piece: InspirationPiece | None = Relationship(back_populates="products")

    @property
    def wrong_gender(self) -> bool:
        """A men's item for an owner who shops women's, or the other way round."""
        from wardrobe.profile import owner_gender

        owner = owner_gender()
        sections = (Gender.MEN, Gender.WOMEN)
        return owner in sections and self.gender in sections and self.gender != owner

    @property
    def buyable(self) -> bool:
        """Priced in the configured currency, for the owner's section, not out of their size."""
        return bool(self.local_price and self.in_my_size is not False and not self.wrong_gender)

    @property
    def unit_price(self) -> float | None:
        """Price per item of a multipack, in the configured currency."""
        return None if self.local_price is None else round(self.local_price / self.pack_size, 2)

    @property
    def sort_price(self) -> float:
        return self.local_total if self.local_total is not None else float("inf")

    @property
    def local_price(self) -> float | None:
        """The price in the configured currency; foreign prices are converted roughly."""
        from wardrobe.fx import convert

        return convert(self.price, self.currency)

    @property
    def converted(self) -> bool:
        """The local price is an approximate conversion from another currency."""
        return self.currency not in ("", get_settings().currency) and self.local_price is not None

    @property
    def local_shipping(self) -> float | None:
        from wardrobe.fx import convert

        return convert(self.shipping_cost, self.currency)

    @property
    def local_total(self) -> float | None:
        """Price plus delivery when the delivery cost is known, in the configured currency."""
        if self.local_price is None:
            return None
        return round(self.local_price + (self.local_shipping or 0), 2)

    @property
    def discount_percent(self) -> int:
        """Discount against the shop's regular price, or against the highest price seen."""
        reference = self.regular_price or self.highest_price
        if not self.price or not reference or self.price >= reference:
            return 0
        return round(100 * (1 - self.price / reference))

    @property
    def readings(self) -> list["PricePoint"]:
        """Price history comparable with the current price: a shop may answer in another
        currency than before, and a price of 0 is a misread page."""
        return [p for p in self.history if p.price > 0 and p.currency in ("", self.currency)]

    @property
    def own_low_30d(self) -> float | None:
        """Lowest price this app read from the shop page in the 30 days before the latest
        page read. Prices reported by an AI search are not evidence and do not count."""
        read = [p for p in self.readings if p.verified]
        if len(read) < 2:
            return None
        since = read[-1].checked_at - timedelta(days=30)
        earlier = [p.price for p in read[:-1] if p.checked_at >= since]
        return min(earlier) if earlier else None

    @property
    def promo_reference(self) -> tuple[float, str] | None:
        """The 30-day lowest price a discount is judged by, and who says so."""
        if self.lowest_30d is not None:
            return self.lowest_30d, "stated by the shop"
        if (own := self.own_low_30d) is not None:
            return own, "seen by this app on the shop page"
        return None

    @property
    def size_matters(self) -> bool:
        """Clothes and shoes come in sizes; accessories, bags and gadgets mostly do not."""
        return self.piece is None or self.piece.base.category in SIZED_CATEGORIES

    @property
    def may_be_gone(self) -> bool:
        """A second-hand find sells once: after a few days without a check it may be gone."""
        if self.match != Match.SECOND_HAND:
            return False
        checked = self.last_checked or self.created_at
        return utcnow() - checked.astimezone() > SECOND_HAND_FRESH

    @property
    def blocked(self) -> bool:
        """The shop refuses automatic price checks (the page answers 401/403/429)."""
        return bool(BLOCKED_ERROR.search(self.last_error))

    @property
    def promo(self) -> str:
        """Whether the current discount is genuine.

        "real": cheaper than the 30-day lowest the shop states (or, when it states none,
        than every price this app saw in the last 30 days). "inflated": shown as a
        discount, but not below the 30-day lowest. "" when there is no discount or no
        30-day reference to judge it by.
        """
        if not self.price or (found := self.promo_reference) is None:
            return ""
        reference = found[0]
        if self.price < reference * 0.995:
            return "real"
        return "inflated" if self.discount_percent else ""

    def sparkline(self, width: int = 300, height: int = 80) -> str:
        """SVG polyline points for the price history ("" with fewer than two points)."""
        prices = [point.price for point in self.readings]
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
    lowest_30d: float | None = None
    currency: str = ""
    verified: bool = False  # read from the shop page (not reported by an AI search)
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


class Outfit(Worn, table=True):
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
    created_at: datetime = Field(default_factory=utcnow)

    counted: str = ""  # ids of the items today's wear counted for, so its undo is exact

    items: list[Item] = Relationship(link_model=OutfitItem)

    @property
    def title(self) -> str:
        """Its name, or else its two main pieces: "Quarter-zip sweatshirt + cargo trousers"."""
        main = sorted(self.items, key=lambda i: WEAR_ORDER.index(i.category))
        main = [i for i in main if i.category != Category.OUTERWEAR][:2] or main
        text = self.name or " + ".join(i.short_name for i in main) or f"Outfit #{self.id}"
        return text[0].upper() + text[1:]

    def wear(self, day: date | None = None) -> None:
        counted = [str(item.id) for item in self.items if item.count_wear(day)]
        if self.count_wear(day) and self.worn_today:
            self.counted = ",".join(counted)

    def unwear(self) -> None:
        if self.worn_today:
            counted = split_csv(self.counted)
            for item in self.items:
                if str(item.id) in counted:
                    item.uncount_today()
        self.uncount_today()
        self.counted = ""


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
    sold_price: float | None = None  # what the buyer paid, often less than was asked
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


class JobRecord(SQLModel, table=True):
    """A search or look breakdown, kept in the database so every app process (the web
    server, the CLI, scripts) sees the others' work and can ask to cancel it."""

    id: int | None = Field(default=None, primary_key=True)
    pid: int = 0  # process running it
    kind: str = ""
    title: str = ""
    href: str = ""
    inspiration_id: int | None = None
    piece_id: int | None = None
    stage: str = "waiting"
    started: float = 0.0  # unix time
    finished: float | None = None
    error: str = ""
    cancel_requested: bool = False
    used_five_hour: float | None = None  # % of the 5-hour limit the job used
    # What a search of one piece changed (see wardrobe.results); empty for other jobs.
    best_before: int | None = None  # product ids of the best buy
    best_after: int | None = None
    price_before: float | None = None  # in the configured currency, with delivery
    price_after: float | None = None
    shop_after: str = ""
    kept_pick: bool = False  # the owner's own pick stays; "after" is a cheaper offer
    new_offers: int | None = None  # kept after the photo check; None: not noted
