"""Reading prices from product pages and recording price history.

Most shops embed schema.org ``Product``/``Offer`` JSON-LD or Open Graph product meta
tags for search engines; we read those instead of scraping shop-specific markup.
"""

import json
import re
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlmodel import Session, col, select

from wardrobe.config import get_settings
from wardrobe.models import PricePoint, Product, utcnow

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
PARALLEL_FETCHES = 8


@dataclass
class PriceInfo:
    price: float
    currency: str = ""
    regular_price: float | None = None
    title: str = ""
    image_url: str = ""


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
                    )
    return None


def meta(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return tag["content"]
    return ""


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
    info.title = info.title or meta(soup, "og:title") or (soup.title.string if soup.title else "")
    info.image_url = info.image_url or meta(soup, "og:image")
    return info


def fetch_price(url: str, client: httpx.Client) -> PriceInfo:
    response = client.get(url)
    response.raise_for_status()
    info = parse_price_page(response.text)
    if info is None:
        raise ValueError("no price found on the page")
    return info


def shop_name(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def record_price(session: Session, product: Product, info: PriceInfo) -> None:
    product.title = product.title or (info.title or "").strip()
    product.image_url = product.image_url or info.image_url
    product.currency = info.currency or product.currency
    product.price = info.price
    product.regular_price = info.regular_price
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
            currency=product.currency,
        )
    )
    session.add(product)


def http_client() -> httpx.Client:
    s = get_settings()
    language = f"{s.language}-{s.country.upper()},{s.language};q=0.9,en;q=0.5"
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, "Accept-Language": language},
        timeout=20,
        follow_redirects=True,
    )


def refresh(session: Session, products: Iterable[Product]) -> list[Product]:
    """Fetch current prices (in parallel) and record them; return products that got cheaper.

    Failures are stored on the product (``last_error``) rather than raised.
    """
    products = list(products)

    def fetch(product: Product) -> PriceInfo | Exception:
        try:
            return fetch_price(product.url, client)
        except (httpx.HTTPError, ValueError) as exc:
            return exc

    with http_client() as client, ThreadPoolExecutor(PARALLEL_FETCHES) as pool:
        results = list(pool.map(fetch, products))

    dropped = []
    for product, result in zip(products, results, strict=True):
        if isinstance(result, Exception):
            product.last_error = str(result)[:300]
            product.last_checked = utcnow()
            session.add(product)
            continue
        if product.price is not None and result.price < product.price:
            dropped.append(product)
        record_price(session, product, result)
    session.commit()
    return dropped


def refresh_all(session: Session) -> list[Product]:
    return refresh(session, session.exec(select(Product).where(col(Product.tracked))).all())
