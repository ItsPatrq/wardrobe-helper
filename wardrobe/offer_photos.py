"""Our own small copies of offer photos.

Second-hand listings vanish and some shops block showing their images elsewhere, so the
photo an offer was judged by is kept: the buy list can always show what was wanted.
"""

import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

import httpx
from sqlalchemy import event
from sqlmodel import Session

from wardrobe.models import Product
from wardrobe.storage import delete_media, save_small

logger = logging.getLogger(__name__)
PARALLEL = 8


def keep(session: Session, products: Iterable[Product]) -> int:
    """Save a copy of every photo not kept yet; return how many were saved."""
    from wardrobe.pricing import http_client
    from wardrobe.url_import import URLImportError, download_image

    missing = [
        p
        for p in products
        if p.image_url.startswith("http") and not p.photo and not p.photo_rejection
    ]
    if not missing:
        return 0

    def fetch(url: str) -> str | None:
        try:
            return download_image(url, client, "offers", save_small)
        except (httpx.HTTPError, URLImportError, ValueError) as exc:
            logger.debug("No copy of %s: %s", url, exc)
            return None

    # One file per product: a page offered for two pieces must survive losing one of them.
    with http_client() as client, ThreadPoolExecutor(PARALLEL) as pool:
        copies = list(pool.map(fetch, [p.image_url for p in missing]))
    for product, copy in zip(missing, copies, strict=True):
        if copy:
            product.photo = copy
            session.add(product)
    session.commit()
    return sum(bool(copy) for copy in copies)


@event.listens_for(Product, "after_delete")
def forget(_mapper, _connection, product: Product) -> None:
    delete_media(product.photo)
