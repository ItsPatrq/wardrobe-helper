"""Add to my wardrobe: turn a found product or a look's piece into a wardrobe item.

Closes the loop inspiration → shop → wardrobe: the item form opens pre-filled from the
piece (name, category, colour, material, brand) and the product (title, price, image),
the product stops being price-tracked, and the item remembers where it came from so
the look shows the piece as owned.
"""

from contextlib import suppress
from datetime import date

import httpx

from wardrobe.models import Decision, InspirationPiece, Item, Product
from wardrobe.pricing import http_client
from wardrobe.storage import NotAnImage, media_file, save_file
from wardrobe.url_import import URLImportError, download_image


def prefilled_item(piece: InspirationPiece | None, product: Product | None) -> Item:
    """An unsaved item filled from what the look and the shop know about it."""
    item = Item(name="", piece_id=piece and piece.id, product_id=product and product.id)
    if piece is not None:
        item.name, item.category, item.color = piece.name, piece.category, piece.color
        item.material, item.brand = piece.material, piece.brand_guess
    if product is not None:
        item.name = product.title or item.name
        item.purchase_price = product.local_price
        item.purchase_date = date.today()
        item.notes = f"Bought from {product.shop}: {product.url}"
    return item


def photo_for(piece: InspirationPiece | None, product: Product | None) -> str | None:
    """A photo for the new item: the product image, else the piece cut from the look."""
    if product is not None and product.image_url:  # full size, while the shop still has it
        try:
            with http_client() as client:
                return download_image(product.image_url, client, "items")
        except (httpx.HTTPError, URLImportError):
            pass  # fall back to our own copy, then to the crop
    for copy in (product and product.photo, piece and piece.crop):
        if copy:
            with suppress(NotAnImage):
                return save_file(media_file(copy), "items")
    return None


def mark_bought(product: Product | None) -> None:
    """Stop checking the price of something the owner has bought."""
    if product is not None and product.tracked:
        product.tracked, product.paused_by_purchase = False, True


def decide(piece: InspirationPiece, decision: Decision) -> None:
    """Record what the owner decided about a piece. Buying it stops the price checks of
    all its offers; taking that back resumes the ones that were checked before."""
    base = piece.base
    base.decision = decision
    for product in base.products:
        if decision == Decision.BOUGHT:
            mark_bought(product)
        elif product.paused_by_purchase:
            product.tracked, product.paused_by_purchase = True, False
