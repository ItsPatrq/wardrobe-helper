"""Finding concrete products for an inspiration piece."""

from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from wardrobe.ai import AI, web_search_tool
from wardrobe.config import get_settings
from wardrobe.models import InspirationPiece, Product
from wardrobe.pricing import PriceInfo, record_price, shop_name


class ProductCandidate(BaseModel):
    title: str
    shop: str
    url: str = Field(description="Direct product page URL found in search results")
    price: float | None = Field(description="Current price as a number, if shown")
    regular_price: float | None = Field(description="Pre-sale price if discounted, else null")
    currency: str = Field(description="ISO 4217 code")
    image_url: str = ""


class ProductSearch(BaseModel):
    products: list[ProductCandidate]


def search_prompt(piece: InspirationPiece) -> str:
    s = get_settings()
    return (
        f"Find up to 6 products that match this item and can be bought online with "
        f"delivery to country {s.country}, preferring shops based in or localised for "
        f"{s.country} and prices in {s.currency}. Include both affordable alternatives "
        f"and the exact item if it can be identified.\n\n"
        f"Item: {piece.name}\nCategory: {piece.category.value}\nColour: {piece.color}\n"
        f"Material: {piece.material}\nFit: {piece.fit}\nDetails: {piece.details}\n"
        f"Brand guess: {piece.brand_guess or 'unknown'}\n"
        f"Search ideas: {piece.search_query} / {piece.search_query_local}\n\n"
        "Only return product page URLs that appeared in your search results."
    )


def find_products(session: Session, piece: InspirationPiece, ai: AI) -> list[Product]:
    """Search the web for the piece and save new candidates as tracked products."""
    result = ai.extract(
        ProductSearch,
        search_prompt(piece),
        tools=[web_search_tool(get_settings().country)],
    )
    urls = [candidate.url for candidate in result.products]
    known = set(session.exec(select(Product.url).where(col(Product.url).in_(urls))).all())
    added = []
    for candidate in result.products:
        if not candidate.url.startswith("http") or candidate.url in known:
            continue
        known.add(candidate.url)
        product = Product(
            url=candidate.url,
            title=candidate.title,
            shop=candidate.shop or shop_name(candidate.url),
            image_url=candidate.image_url,
            currency=candidate.currency,
            piece_id=piece.id,
        )
        session.add(product)
        session.flush()  # assign an id for the first price point
        if candidate.price is not None:
            info = PriceInfo(candidate.price, candidate.currency, candidate.regular_price)
            record_price(session, product, info)
        added.append(product)
    session.commit()
    return added
