"""Reading prices from product pages and recording price history.

Most shops embed schema.org ``Product``/``Offer`` JSON-LD or Open Graph product meta
tags for search engines; we read those instead of scraping shop-specific markup.
"""

import json
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlmodel import Session, col, select

from wardrobe.models import PricePoint, Product, utcnow

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "pl,en;q=0.8",
}


@dataclass
class PriceInfo:
    price: float
    currency: str = ""
    regular_price: float | None = None
    title: str = ""
    image_url: str = ""


def to_number(value) -> float | None:
    """Parse prices like 199, "199.99", "1 299,00 zł" or "1,299.00"."""
    if isinstance(value, int | float):
        return float(value)
    if not isinstance(value, str):
        return None
    text = re.sub(r"[^\d,.]", "", value)
    if not text:
        return None
    if "," in text and "." in text:  # the later separator is the decimal one
        text = (
            text.replace(",", "")
            if text.rfind(".") > text.rfind(",")
            else text.replace(".", "").replace(",", ".")
        )
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def walk_json_ld(node):
    """Yield every dict in a JSON-LD document (handles @graph and nested lists)."""
    if isinstance(node, list):
        for child in node:
            yield from walk_json_ld(child)
    elif isinstance(node, dict):
        yield node
        for value in node.values():
            if isinstance(value, dict | list):
                yield from walk_json_ld(value)


def is_type(node: dict, name: str) -> bool:
    kind = node.get("@type")
    return name in kind if isinstance(kind, list) else kind == name


def from_json_ld(soup: BeautifulSoup) -> PriceInfo | None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            document = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        for product in (n for n in walk_json_ld(document) if is_type(n, "Product")):
            offers = product.get("offers") or {}
            for offer in walk_json_ld(offers):
                price = to_number(offer.get("price") or offer.get("lowPrice"))
                if price is None:
                    spec = offer.get("priceSpecification") or {}
                    price = to_number(spec.get("price") if isinstance(spec, dict) else None)
                if price is None:
                    continue
                image = product.get("image")
                if isinstance(image, list):
                    image = image[0] if image else ""
                if isinstance(image, dict):
                    image = image.get("url", "")
                return PriceInfo(
                    price=price,
                    currency=offer.get("priceCurrency", ""),
                    title=product.get("name", ""),
                    image_url=image or "",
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
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.")


def record_price(session: Session, product: Product, info: PriceInfo) -> None:
    product.title = product.title or info.title.strip()
    product.image_url = product.image_url or info.image_url
    product.currency = info.currency or product.currency
    product.price = info.price
    product.regular_price = info.regular_price
    product.lowest_price = min(info.price, product.lowest_price or info.price)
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


def refresh_product(session: Session, product: Product, client: httpx.Client) -> bool:
    """Fetch the current price. Returns True when the price dropped since last check."""
    previous = product.price
    try:
        info = fetch_price(product.url, client)
    except (httpx.HTTPError, ValueError) as exc:
        product.last_error = str(exc)[:300]
        product.last_checked = utcnow()
        session.add(product)
        return False
    record_price(session, product, info)
    return previous is not None and info.price < previous


def http_client() -> httpx.Client:
    return httpx.Client(headers=HEADERS, timeout=20, follow_redirects=True)


def refresh_all(session: Session) -> list[Product]:
    """Refresh every tracked product; return the ones whose price dropped."""
    products = session.exec(select(Product).where(col(Product.tracked))).all()
    with http_client() as client:
        dropped = [p for p in products if refresh_product(session, p, client)]
    session.commit()
    return dropped
