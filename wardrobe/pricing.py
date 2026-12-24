"""Reading prices from product pages and recording price history.

Most shops embed schema.org ``Product``/``Offer`` JSON-LD or Open Graph product meta
tags for search engines; we read those instead of scraping shop-specific markup.
"""

import json
import logging
import re
import threading
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from html import unescape
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlmodel import Session, col, select

from wardrobe import offer_photos
from wardrobe.config import get_settings
from wardrobe.models import BodyProfile, Category, Match, PricePoint, Product, utcnow
from wardrobe.profile import guess_gender

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
PARALLEL_FETCHES = 8
AUTO_CHECK_SECONDS = 15 * 60  # how often the app looks whether a price check is due

logger = logging.getLogger(__name__)


@dataclass
class PriceInfo:
    price: float
    currency: str = ""
    regular_price: float | None = None
    title: str = ""
    image_url: str = ""
    gender: str = ""  # as the page states it, e.g. "male", "Women", "unisex"
    # The shop's own "lowest price in the 30 days before the discount" (EU Omnibus rule).
    lowest_30d: float | None = None


def to_number(value) -> float | None:
    """Parse prices like 199, "199.99", "1 299,00 zł", "1,299.00" or "1.299"."""
    if isinstance(value, int | float):
        return float(value)
    if not isinstance(value, str):
        return None
    text = re.sub(r"[^\d,.]", "", value)
    if not text:
        return None
    separators = [i for i, ch in enumerate(text) if ch in ",."]
    if separators:
        last = separators[-1]
        # A lone separator followed by exactly three digits groups thousands ("1,299").
        decimal = not (len(separators) == 1 and len(text) - last - 1 == 3)
        whole = re.sub(r"[,.]", "", text[:last] if decimal else text)
        text = f"{whole}.{text[last + 1 :]}" if decimal else whole
    try:
        return float(text)
    except ValueError:
        return None


def walk(node) -> Iterator[dict]:
    """Yield every dict in a JSON-LD document (handles @graph and nested lists)."""
    if isinstance(node, list):
        for child in node:
            yield from walk(child)
    elif isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)


def is_type(node: dict, name: str) -> bool:
    kind = node.get("@type")
    return name in kind if isinstance(kind, list) else kind == name


def first_url(image) -> str:
    if isinstance(image, list):
        image = image[0] if image else ""
    if isinstance(image, dict):
        image = image.get("url", "")
    return image if isinstance(image, str) else ""


def offer_price(offer: dict) -> float | None:
    spec = offer.get("priceSpecification")
    nested = spec.get("price") if isinstance(spec, dict) else None
    return to_number(offer.get("price") or offer.get("lowPrice") or nested)


def json_ld_documents(soup: BeautifulSoup) -> Iterator:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            yield json.loads(script.string or "")
        except json.JSONDecodeError:
            continue


def stated_gender(product: dict) -> str:
    """schema.org ``audience.suggestedGender`` (or Google's ``gender``) of a Product."""
    audience = product.get("audience")
    if isinstance(audience, list):
        audience = audience[0] if audience else {}
    stated = (audience or {}).get("suggestedGender") if isinstance(audience, dict) else None
    return str(stated or product.get("gender") or "")


def from_json_ld(soup: BeautifulSoup) -> PriceInfo | None:
    for document in json_ld_documents(soup):
        for product in (node for node in walk(document) if is_type(node, "Product")):
            for offer in walk(product.get("offers") or []):
                if (price := offer_price(offer)) is not None:
                    return PriceInfo(
                        price=price,
                        currency=offer.get("priceCurrency", ""),
                        title=product.get("name", ""),
                        image_url=first_url(product.get("image")),
                        gender=stated_gender(product),
                    )
    return None


def meta(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return tag["content"]
    return ""


# "Najniższa cena z 30 dni przed obniżką: 92,65 zł", "Lowest price in the last 30 days:
# £22.44", "Niedrigster Preis der letzten 30 Tage: 39,99 €" — EU shops must state it next
# to every discount, which tells a real discount from a raised-then-cut "regular" price.
OMNIBUS = re.compile(
    r"(?:najni[żz]sza\s+cena|lowest\s+price|niedrigster\s+preis|prix\s+le\s+plus\s+bas)"
    r"[^\d]{0,90}?30[^\d]{1,90}?(\d[\d\s\u00a0.,]*\d|\d)",
    re.IGNORECASE,
)


def omnibus_price(text: str) -> float | None:
    """The 30-day lowest price a shop states next to a discount, if the page has one."""
    match = OMNIBUS.search(text)
    return to_number(match.group(1)) if match else None


def parse_price_page(html: str) -> PriceInfo | None:
    soup = BeautifulSoup(html, "html.parser")
    info = from_json_ld(soup)
    if info is None:
        price = to_number(meta(soup, "product:price:amount", "og:price:amount"))
        if price is None:
            return None
        info = PriceInfo(price, meta(soup, "product:price:currency", "og:price:currency"))
    regular = to_number(meta(soup, "product:original_price:amount"))
    if regular and regular > info.price:
        info.regular_price = regular
    title = info.title or meta(soup, "og:title") or (soup.title.string if soup.title else "")
    # Some shops encode entities twice ("5&amp;quot;"), leaving "&quot;" after parsing.
    info.title = unescape(title or "").strip()
    info.image_url = info.image_url or meta(soup, "og:image")
    info.gender = info.gender or meta(soup, "product:gender", "og:product:gender")
    info.lowest_30d = omnibus_price(soup.get_text(" "))
    return info


class PageGone(ValueError):
    """The shop answered, but with something other than the product (it is gone)."""


ZARA_CURRENCIES = {"pl": "PLN", "gb": "GBP", "us": "USD", "ch": "CHF", "cz": "CZK", "se": "SEK"}


def is_zara(url: str) -> bool:
    return shop_name(url).endswith("zara.com")


def fetch_zara(url: str, client: httpx.Client) -> PriceInfo:
    """Zara pages are rendered in the browser and send discontinued products to search.

    Its ``?ajax=true`` JSON says which: 410 for a product that is gone, the product
    (name, price, image) for one that exists.
    """
    response = client.get(url.split("?")[0], params={"ajax": "true"})
    response.raise_for_status()
    data = response.json()
    product = data.get("product")
    if not product:
        raise PageGone("Zara shows a search page instead of this product")
    colors = (product.get("detail") or {}).get("colors") or [{}]
    price = colors[0].get("price")
    if price is None:
        raise ValueError("no price found on the page")
    media = colors[0].get("xmedia") or [{}]
    country = urlparse(url).path.strip("/").split("/")[0]
    return PriceInfo(
        price / 100,  # in minor units
        ZARA_CURRENCIES.get(country, "EUR"),
        title=product.get("name", ""),
        image_url=(media[0].get("url") or "").replace("&w={width}", ""),
    )


def fetch_price(url: str, client: httpx.Client) -> PriceInfo:
    if is_zara(url):
        return fetch_zara(url, client)
    response = client.get(url)
    response.raise_for_status()
    info = parse_price_page(response.text)
    if info is None:
        raise ValueError("no price found on the page")
    if info.price <= 0:
        raise ValueError("the page shows a price of 0")
    return info


def shop_name(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def record_price(
    session: Session, product: Product, info: PriceInfo, verified: bool = False
) -> None:
    """Store a price reading; ``verified`` when it was read from the shop's own page.

    A price of 0 is a misread, not an offer: it is ignored.
    """
    if info.price <= 0:
        return
    product.title = product.title or (info.title or "").strip()
    product.image_url = product.image_url or info.image_url
    if not product.gender:
        product.gender = guess_gender(info.gender, info.title)
    currency = info.currency or product.currency
    if currency != product.currency:  # prices in another currency cannot be compared
        product.lowest_price = product.highest_price = None
    product.currency = currency
    product.price = info.price
    product.regular_price = info.regular_price
    product.lowest_30d = info.lowest_30d
    seen = [p for p in (product.lowest_price, product.highest_price) if p is not None]
    product.lowest_price = min([info.price, *seen])
    product.highest_price = max([info.price, *seen])
    product.last_checked = utcnow()
    product.last_error = ""
    session.add(
        PricePoint(
            product_id=product.id,
            price=info.price,
            regular_price=info.regular_price,
            lowest_30d=info.lowest_30d,
            currency=product.currency,
            verified=verified,
        )
    )
    if product.in_my_size is None:
        product.in_my_size = size_from_text(session, product)
    session.add(product)


def size_from_text(session: Session, product: Product) -> bool | None:
    """Whether the sizes named in the offer's title or note include the owner's."""
    from wardrobe.sizes import fits

    profile = session.get(BodyProfile, 1)
    if profile is None:
        return None
    category = product.piece.base.category if product.piece else Category.OTHER
    return fits(f"{product.title} {product.note}", category, profile)


def http_client(user_agent: str = USER_AGENT) -> httpx.Client:
    s = get_settings()
    language = f"{s.language}-{s.country.upper()},{s.language};q=0.9,en;q=0.5"
    return httpx.Client(
        headers={"User-Agent": user_agent, "Accept-Language": language},
        timeout=20,
        follow_redirects=True,
    )


GONE = (404, 410)


def refresh(
    session: Session, products: Iterable[Product], drop_missing: bool = False
) -> list[Product]:
    """Fetch current prices (in parallel) and record them; return products that got cheaper.

    Failures are stored on the product (``last_error``) rather than raised, and the
    product is no longer ``verified``. With ``drop_missing`` (used to validate freshly
    found products) a page that does not exist is deleted instead.
    """
    products = list(products)
    urls = [product.url for product in products]  # read here: sessions are not thread-safe
    unique_urls = list(dict.fromkeys(urls))  # a page shared by several pieces is read once

    def fetch(url: str) -> PriceInfo | Exception:
        try:
            return fetch_price(url, client)
        except (httpx.HTTPError, ValueError) as exc:
            return exc

    with http_client() as client, ThreadPoolExecutor(PARALLEL_FETCHES) as pool:
        by_url = dict(zip(unique_urls, pool.map(fetch, unique_urls), strict=True))
    results = [by_url[url] for url in urls]

    dropped = []
    for product, result in zip(products, results, strict=True):
        if isinstance(result, Exception):
            gone = isinstance(result, PageGone) or (
                isinstance(result, httpx.HTTPStatusError) and result.response.status_code in GONE
            )
            if drop_missing and gone:
                session.delete(product)
                continue
            product.last_error = str(result)[:300]
            product.last_checked = utcnow()
            product.verified = False
            session.add(product)
            continue
        if product.price is not None and result.price < product.price:
            dropped.append(product)
        record_price(session, product, result, verified=True)
        product.verified = True
    session.commit()
    offer_photos.keep(session, [p for p in products if p in session])
    return dropped


TRACKED = (col(Product.tracked), Product.photo_rejection == "")
SECOND_HAND_SHARE = 1 / 3  # listings sell fast: checked three times as often


def refresh_all(session: Session) -> list[Product]:
    """Check every tracked price (offers the photo check turned down are skipped)."""
    return refresh(session, session.exec(select(Product).where(*TRACKED)).all())


def due_products(session: Session, hours: float) -> list[Product]:
    """Tracked products last checked longer ago than ``hours`` (second-hand listings:
    a third of that), or never."""
    now = utcnow()

    def due(product: Product) -> bool:
        if product.last_checked is None:
            return True
        share = SECOND_HAND_SHARE if product.match == Match.SECOND_HAND else 1
        return now - product.last_checked > timedelta(hours=hours * share)

    return [p for p in session.exec(select(Product).where(*TRACKED)) if due(p)]


def check_prices_if_due(hours: float) -> list[Product]:
    """One automatic round: refresh every tracked price when due; log new deals."""
    from wardrobe.db import get_engine

    with Session(get_engine()) as session:
        due = due_products(session, hours)
        if not due:
            return []
        before = {p.id: p.promo for p in due}
        dropped = refresh(session, due)
        fresh = [p for p in due if p in session and p.promo == "real" and before[p.id] != "real"]
        for p in dropped:
            logger.info("Price drop: %s — %s %s (%s)", p.title, p.price, p.currency, p.url)
        for p in fresh:
            logger.info(
                "New real deal: %s — %s %s, 30-day lowest %s (%s)",
                *(p.title, p.price, p.currency, p.lowest_30d, p.url),
            )
        return dropped


def start_auto_checks(hours: float) -> threading.Event | None:
    """Check prices in the background while the app runs; set the event to stop."""
    if hours <= 0:
        return None
    stop = threading.Event()

    def loop() -> None:
        while True:
            try:
                check_prices_if_due(hours)
            except Exception:  # a failed round must not end the checks for good
                logger.exception("Automatic price check failed")
            if stop.wait(AUTO_CHECK_SECONDS):
                return

    threading.Thread(target=loop, name="price-checks", daemon=True).start()
    return stop
