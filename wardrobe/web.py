"""Shared web helpers: Jinja templates and common dependencies."""

import json
import re
import time
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode, urlparse

from fastapi import Depends, Form, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from PIL import Image
from sqlmodel import Session

from wardrobe import jobs, limits, results
from wardrobe.ai import NOT_CONFIGURED, ai_enabled
from wardrobe.buying import best_offer, shop_label
from wardrobe.config import get_settings
from wardrobe.db import get_session
from wardrobe.kinds import counted, kind_of, plural
from wardrobe.matching import owned_like
from wardrobe.models import (
    WEAR_ORDER,
    Category,
    Condition,
    Formality,
    Gender,
    ItemStatus,
    ListingStatus,
    LookStatus,
    Match,
    Season,
)
from wardrobe.storage import media_file, thumb_of

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
STATIC = Path(__file__).parent / "static"


def asset_version() -> int:
    """Changes whenever a static file does, so browsers never keep an outdated copy."""
    return max(path.stat().st_mtime_ns for path in STATIC.iterdir())


templates.env.globals.update(
    settings=get_settings,
    asset_version=asset_version,
    ai_enabled=ai_enabled,
    ai_not_configured=NOT_CONFIGURED,
    categories=list(Category),
    kinds=WEAR_ORDER,
    formalities=list(Formality),
    seasons=list(Season),
    conditions=list(Condition),
    statuses=list(ItemStatus),
    listing_statuses=list(ListingStatus),
    LookStatus=LookStatus,
    Match=Match,
    Gender=Gender,
)
templates.env.filters["thumb"] = thumb_of


def required_for(piece) -> list[str]:
    """Shops the piece's last search had to cover (fewer for a quick search)."""
    from wardrobe.shopping import MODES, THOROUGH, required_sources

    return [shop.name for shop in required_sources(MODES.get(piece.searched_with, THOROUGH))]


def missed_sources(piece, required: list[str] | None = None) -> list[str]:
    """Required shops the piece's last product search did not report covering."""
    checked = {name.strip().lower() for name in piece.sources_checked.split(",") if name.strip()}
    if required is None:
        required = required_for(piece)
    return [name for name in required if name.lower() not in checked]


IMAGE_SEARCHES = [
    ("Google Images", "https://www.google.com/search?tbm=isch&q={query}"),
    ("Pinterest", "https://www.pinterest.com/search/pins/?q={query}"),
]


def manual_search(piece) -> dict:
    """Names to search by and search links for finding a piece by hand.

    Each link keeps ``{query}`` so the page can swap in the name the owner picks.
    """
    from wardrobe.shops import shops_for

    s = get_settings()
    terms = [t.strip() for t in piece.search_terms.split("|") if t.strip()]
    for extra in (piece.search_query_local, piece.search_query, piece.name):
        if extra and extra.casefold() not in {t.casefold() for t in terms}:
            terms.append(extra)
    shops = [(shop.name, shop.search_url) for shop in shops_for(s.country, s.shops_file)]
    return {"terms": terms, "shops": shops, "images": IMAGE_SEARCHES}


def plan_usage() -> list[dict]:
    """The subscription's 5-hour and weekly limits for the header: % used, reset time.

    Claude Code reports them only while the AI works, so a window may have been reset
    since the last report: then nothing is known to be used.
    """
    now = limits.latest()

    def over(key: str) -> bool:
        return 0 < now.get(f"{key}_resets", 0) <= time.time()

    return [
        {"name": label, "percent": 0 if over(key) else round(now[key] * 100),
         "resets": "" if over(key) else limits.reset_in(key), "over": over(key)}
        for key, label in zip(limits.WINDOWS, ("5 h", "week"), strict=True)
        if key in now
    ]  # fmt: skip


def active_searches() -> int:
    return sum(job.active for job in jobs.all_jobs())


templates.env.globals.update(
    required_for=required_for,
    missed_sources=missed_sources,
    plan_usage=plan_usage,
    manual_search=manual_search,
    active_searches=active_searches,
    jobs_for=jobs.active_for,
    usage_since=limits.used_since,
)


CURRENCY_SYMBOLS = {"PLN": "zł", "EUR": "€", "USD": "$", "GBP": "£"}


def format_money(value: float | None, currency: str = "") -> str:
    """A price as people read it locally: "1 234,56 zł" in Polish, "1234.56 USD" otherwise."""
    if value is None:
        return "—"
    if get_settings().language != "pl":
        return f"{value:.2f} {currency}".strip()
    whole, cents = f"{value:,.2f}".split(".")
    number = f"{whole.replace(',', '\u00a0')},{cents}"
    return f"{number}\u00a0{CURRENCY_SYMBOLS.get(currency, currency)}".strip()


def wardrobe_count() -> int:
    """Owned items (pages that need clothes to work from are hidden while it is 0)."""
    from sqlalchemy import func
    from sqlmodel import select

    from wardrobe.db import get_engine
    from wardrobe.models import Item, ItemStatus

    with Session(get_engine()) as session:
        return session.exec(
            select(func.count()).select_from(Item).where(Item.status == ItemStatus.OWNED)
        ).one()


def new_items() -> int:
    """Photos of clothes added but not checked yet."""
    from wardrobe.clothes import count_drafts
    from wardrobe.db import get_engine

    with Session(get_engine()) as session:
        return count_drafts(session)


def starting() -> bool:
    """Whether home still shows the first steps: no sizes or no look yet."""
    from sqlmodel import select

    from wardrobe.db import get_engine
    from wardrobe.models import Inspiration

    if not sizes_known():
        return True
    with Session(get_engine()) as session:
        return session.exec(select(Inspiration.id).limit(1)).first() is None


def sizes_known() -> bool:
    """Whether the owner told their sizes, which shops are searched for."""
    from wardrobe.db import get_engine
    from wardrobe.models import BodyProfile
    from wardrobe.profile import SIZES

    with Session(get_engine()) as session:
        profile = session.get(BodyProfile, 1)
        return bool(profile and any(getattr(profile, field) for field, _, _ in SIZES))


def days_ago(moment) -> str:
    """ "today", "1 day ago", "12 days ago" """
    from wardrobe.models import utcnow

    if moment is None:
        return ""
    if moment.tzinfo is None:
        moment = moment.astimezone()
    days = (utcnow() - moment).days
    return "today" if days < 1 else f"{days} day{'s' if days != 1 else ''} ago"


def price_chart(product, width: int = 560, height: int = 180) -> dict | None:
    """Points and guide lines for a product's price history chart (None below 2 prices).

    The 30-day lowest the discount is judged by is drawn as a dashed line: a "sale"
    price above it is a raised regular price, visible at a glance.
    """
    history = product.readings
    if len({p.price for p in history}) < 2:  # nothing to see in a flat line
        return None
    reference = product.promo_reference
    values = [p.price for p in history] + ([reference[0]] if reference else [])
    low, high = min(values), max(values)
    span = (high - low) or 1
    pad_x, pad_y = 8, 14
    first, last = history[0].checked_at.timestamp(), history[-1].checked_at.timestamp()
    duration = (last - first) or 1

    def x(moment) -> float:
        return round(pad_x + (moment.timestamp() - first) / duration * (width - 2 * pad_x), 1)

    def y(price: float) -> float:
        return round(height - pad_y - (price - low) / span * (height - 2 * pad_y), 1)

    points = [
        {"x": x(p.checked_at), "y": y(p.price), "price": p.price, "verified": p.verified,
         "date": p.checked_at.strftime("%Y-%m-%d %H:%M")}
        for p in history
    ]  # fmt: skip
    return {
        "width": width,
        "height": height,
        "line": " ".join(f"{p['x']},{p['y']}" for p in points),
        "points": points,
        "reference": {"y": y(reference[0]), "price": reference[0], "source": reference[1]}
        if reference
        else None,
        "low": low,
        "high": high,
        "low_y": y(low),
        "high_y": y(high),
    }


def price_verdict(product) -> tuple[str, str]:
    """One sentence on whether the price is a good one: (kind, text)."""

    def money(value: float) -> str:
        return format_money(value, product.currency)

    def day(moment) -> str:
        return f"{moment.day} {moment:%b}"

    if product.price is None:
        return "unknown", "No price yet: open the shop to see it."
    if product.promo:
        reference, source = product.promo_reference
        if product.promo == "real":
            saved = reference - product.price
            return "real", (
                f"Real deal: {money(saved)} ({saved / reference:.0%}) below the 30-day lowest, "
                f"{money(reference)}, {source}."
            )
        return "inflated", (
            f"Not a discount: it was {money(reference)} within the 30 days before ({source})."
        )
    if product.discount_percent:
        return "unknown", (
            f"Shown as {product.discount_percent}% off, but there is no 30-day price to "
            "judge it by."
        )
    read = [p for p in product.readings if p.verified]
    if len(read) < 2:
        seen = "checked once" if read else "the price was only reported by a search"
        return "unknown", f"Can't tell yet: {seen}."
    if len({p.price for p in read}) == 1:
        return "steady", f"Same price since {day(read[0].checked_at)} ({len(read)} checks)."
    low = min(read, key=lambda p: p.price)
    if product.price <= low.price:
        return "steady", f"The lowest of {len(read)} checks since {day(read[0].checked_at)}."
    return "steady", f"It was {money(low.price)} on {day(low.checked_at)}, the lowest seen."


def by_category(items) -> list[tuple[Category, list]]:
    """Items grouped in the order clothes are put on."""
    groups = [(c, [i for i in items if i.category == c]) for c in WEAR_ORDER]
    return [(category, members) for category, members in groups if members]


def search_cost(pieces: int, mode: str = "thorough") -> str:
    """What searching this many pieces takes: "≈ 42% of 5 h, about 15 min" ("" when no
    such search was finished yet)."""
    used = jobs.estimate(f"search ({mode})")
    if not used or not pieces:
        return ""
    minutes = jobs.estimate_minutes(f"search ({mode})")
    share = round(used * pieces)
    text = f"≈ {share}% of 5 h" if share <= 100 else f"≈ {share / 100:.1f} five-hour windows"
    return text + (f", about {max(1, round(minutes * pieces))} min" if minutes else "")


@lru_cache(maxsize=512)
def photo_size(path: str) -> tuple[int, int]:
    """Width and height of a stored photo; (0, 0) when it cannot be read."""
    try:
        with Image.open(media_file(path)) as image:
            return image.size
    except (OSError, ValueError):
        return 0, 0


def outline(piece) -> str:
    """Where the piece is in its photo, as "left,top,right,bottom" fractions; "" if unknown."""
    box = (piece.box_left, piece.box_top, piece.box_right, piece.box_bottom)
    return "" if None in box else ",".join(f"{side:.4f}" for side in box)


SMALL_PIECE = 0.03  # share of the photo below which a cut-out alone says little
CLOSE_UP = 3  # how many times the piece's own size is shown around it


def close_up(piece) -> dict | None:
    """The part of the photo around a small piece, with the piece's place in it (pixels);
    None for a piece large enough to be recognised by itself."""
    if not outline(piece):
        return None
    width, height = photo_size(piece.inspiration.photo)
    x, y = piece.box_left * width, piece.box_top * height
    w, h = piece.box_right * width - x, piece.box_bottom * height - y
    if not width or w * h >= SMALL_PIECE * width * height:
        return None
    side_w, side_h = min(width, w * CLOSE_UP), min(height, h * CLOSE_UP)
    left = min(max(0, x + w / 2 - side_w / 2), width - side_w)
    top = min(max(0, y + h / 2 - side_h / 2), height - side_h)
    return {
        "view": f"{left:.0f} {top:.0f} {side_w:.0f} {side_h:.0f}",
        "width": width, "height": height,
        "x": round(x), "y": round(y), "w": round(w), "h": round(h),
    }  # fmt: skip


def long_date(day) -> str:
    """Like Tuesday 22 December, with the year when it is not this one."""
    year = "" if day.year == date.today().year else f" {day.year}"
    return f"{day:%A} {day.day} {day:%B}{year}"


templates.env.filters["long_date"] = long_date
templates.env.globals.update(
    by_category=by_category,
    price_verdict=price_verdict,
    price_chart=price_chart,
    wardrobe_count=wardrobe_count,
    sizes_known=sizes_known,
    starting=starting,
    new_items=new_items,
    owned_like=owned_like,
    best_offer=best_offer,
    shop_label=shop_label,
    usage_estimate=jobs.estimate,
    search_cost=search_cost,
    outline=outline,
    close_up=close_up,
    photo_size=photo_size,
    search_result=results.sentence,
    is_new_offer=results.is_new,
    kind_of=kind_of,
    plural=plural,
    counted=counted,
)
templates.env.filters["query"] = lambda values: (
    "?" + urlencode({k: v for k, v in values.items() if v}) if any(values.values()) else ""
)
templates.env.filters["money"] = format_money
templates.env.filters["capitalize_first"] = lambda text: text[:1].upper() + text[1:]
templates.env.filters["days_ago"] = days_ago
templates.env.filters["duration"] = lambda seconds: f"{seconds // 60}:{seconds % 60:02d}"


def link_items(text: str) -> Markup:
    """Escape text and turn "#12" item references into links that say the item's name
    (the number, when the item is gone)."""
    from sqlmodel import col, select

    from wardrobe.db import get_engine
    from wardrobe.models import Item

    reference = re.compile(r"(?<!&)#(\d{1,9})")
    ids = {int(number) for number in reference.findall(text)}
    names = {}
    if ids:
        with Session(get_engine()) as session:
            found = session.exec(select(Item.id, Item.name).where(col(Item.id).in_(ids)))
            names = {item_id: str(escape(name)) for item_id, name in found}

    def link(match: re.Match) -> str:
        label = names.get(int(match[1]), match[0])
        return f'<a href="/wardrobe/{match[1]}">{label}</a>'

    return Markup(reference.sub(link, str(escape(text))))


templates.env.filters["link_items"] = link_items

SessionDep = Annotated[Session, Depends(get_session)]
# Checkbox lists of owned items ("item_id" repeated); empty when nothing is ticked.
ItemIds = Annotated[list[int], Form(alias="item_id", default_factory=list)]


def get_or_404[T](session: Session, model: type[T], object_id: int) -> T:
    obj = session.get(model, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return obj


def from_htmx(request: Request) -> bool:
    """Whether htmx sent the request (the page stays; without JavaScript it reloads)."""
    return request.headers.get("hx-request") == "true"


def event(name: str, **detail) -> Response:
    """Answer htmx with nothing to swap and an event static/app.js acts on."""
    return Response(status_code=204, headers={"HX-Trigger": json.dumps({name: detail})})


RELOAD = {"HX-Refresh": "true"}  # htmx reloads the whole page


def back_to(request: Request, fallback: str) -> str:
    """The page the request came from (same site only), else ``fallback``."""
    referer = urlparse(request.headers.get("referer", ""))
    if referer.netloc == request.url.netloc and referer.path.startswith("/"):
        return referer.path + (f"?{referer.query}" if referer.query else "")
    return fallback


def redirect(url: str, error: str | None = None) -> RedirectResponse:
    """303 redirect after a POST, optionally carrying a short error message to display.

    Only same-site paths are allowed, so form-supplied targets cannot leave the app.
    """
    if not url.startswith("/") or url[1:2] in ("/", "\\"):
        url = "/"
    if error:
        url, _, place = url.partition("#")
        url = f"{url}{'&' if '?' in url else '?'}{urlencode({'error': error[:300]})}"
        url += f"#{place}" if place else ""
    return RedirectResponse(url, status_code=303)
