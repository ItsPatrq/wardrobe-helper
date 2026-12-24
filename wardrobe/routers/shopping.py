"""Shopping: where to buy inspiration pieces, and price tracking for products."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Form, Query, Request
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe import look
from wardrobe.buying import best_offer, blocked_shops, shop_label
from wardrobe.catalogue import current_deals
from wardrobe.config import get_settings
from wardrobe.models import (
    OWNER_GONE,
    OWNER_REJECTED,
    Inspiration,
    InspirationPiece,
    Match,
    Product,
)
from wardrobe.pricing import PriceInfo, record_price, refresh, refresh_all, shop_name
from wardrobe.web import (
    SessionDep,
    back_to,
    event,
    format_money,
    from_htmx,
    get_or_404,
    redirect,
    templates,
)

router = APIRouter(prefix="/shopping", tags=["shopping"])


PAGE_SIZE = 50
SORTS = {
    "newest": lambda p: -p.created_at.timestamp(),
    "price": lambda p: p.sort_price,
    "discount": lambda p: -p.discount_percent,
    "checked": lambda p: -(p.last_checked.timestamp() if p.last_checked else 0),
}


def matches_filters(p: Product, f: dict) -> bool:
    """Whether a tracked product passes the shopping page's filters."""
    if bool(p.photo_rejection) != f["rejected"]:
        return False
    if f["promo"] == "real" and p.promo != "real":
        return False
    if f["promo"] == "markdown" and not p.discount_percent:
        return False
    if f["size"] and p.in_my_size is not True:
        return False
    if f["checked"] and not p.verified:
        return False
    if f["shop"] and p.shop != f["shop"]:
        return False
    if f["domain"] and shop_name(p.url) != f["domain"]:
        return False
    piece = p.piece.base if p.piece else None
    if f["category"] and (piece is None or piece.category.value != f["category"]):
        return False
    if f["look"] and (p.piece is None or p.piece.inspiration_id != f["look"]):
        return False
    text = f["q"].casefold()
    return not text or text in f"{p.title} {p.shop} {piece.name if piece else ''}".casefold()


@router.get("")
def overview(
    request: Request,
    session: SessionDep,
    error: str = "",
    promo: str = "",
    size: bool = False,
    checked: bool = False,
    category: str = "",
    look_id: Annotated[int | None, Query(alias="look")] = None,
    shop: str = "",
    domain_name: Annotated[str, Query(alias="domain")] = "",
    q: str = "",
    rejected: bool = False,
    sort: str = "newest",
    page: Annotated[int, Query(ge=1)] = 1,
):
    products = list(
        session.exec(
            select(Product).options(selectinload(Product.piece), selectinload(Product.history))
        )
    )
    filters = {
        "promo": promo, "size": size, "checked": checked, "category": category, "look": look_id,
        "shop": shop, "domain": domain_name, "q": q.strip(), "rejected": rejected,
    }  # fmt: skip
    chosen = sorted(
        (p for p in products if matches_filters(p, filters)), key=SORTS.get(sort, SORTS["newest"])
    )
    pages = max(1, -(-len(chosen) // PAGE_SIZE))
    page = min(page, pages)
    filtered = any(v for k, v in filters.items()) or sort != "newest"
    deals = [] if filtered or page > 1 else current_deals(session)
    looks = {p.piece.inspiration_id for p in products if p.piece}
    params = {k: v for k, v in request.query_params.items() if k != "page"}
    return templates.TemplateResponse(
        request,
        "shopping/overview.html",
        {
            "products": chosen[(page - 1) * PAGE_SIZE : page * PAGE_SIZE],
            "found": len(chosen),
            "page": page,
            "pages": pages,
            "page_query": urlencode(params),
            "filters": filters,
            "sort": sort,
            "filtered": filtered,
            "deals": deals,
            "shops": sorted({p.shop for p in products if p.shop}),
            "looks": sorted(
                session.exec(select(Inspiration).where(col(Inspiration.id).in_(looks))),
                key=lambda i: -i.id,
            ),
            "rejected_count": sum(bool(p.photo_rejection) for p in products),
            "blocked": blocked_shops(products),
            "error": error,
        },
    )


@router.post("/refresh")
def refresh_everything(session: SessionDep):
    refresh_all(session)
    return redirect("/shopping")


@router.get("/pieces/{piece_id}")
def piece_shopping(request: Request, session: SessionDep, piece_id: int, error: str = ""):
    piece = get_or_404(session, InspirationPiece, piece_id)
    products = piece.offers()  # cheapest first
    return templates.TemplateResponse(
        request,
        "shopping/piece.html",
        {
            "piece": piece,
            "products": products,
            "error": error,
        },
    )


def start_search(
    request: Request, background: BackgroundTasks, piece: InspirationPiece, kind: str, mode: str
):
    """Run a piece's search in the background and go back to where the button was."""
    if not ai_module.ai_enabled():
        return redirect(back_to(request, f"/shopping/pieces/{piece.id}"), ai_module.NOT_CONFIGURED)
    if job := look.start_piece_search(piece, kind, mode):
        background.add_task(look.search_piece, job.id, piece.id, kind, mode)
    return redirect(back_to(request, f"/inspirations/{piece.inspiration_id}"))


@router.post("/pieces/{piece_id}/lookalikes")
def lookalikes_for_piece(
    request: Request,
    session: SessionDep,
    background: BackgroundTasks,
    piece_id: int,
    mode: Annotated[str, Form()] = "",
):
    """Much cheaper items that look very similar (at most half the best match's price)."""
    piece = get_or_404(session, InspirationPiece, piece_id)
    return start_search(request, background, piece, "lookalikes", mode)


@router.post("/pieces/{piece_id}/find")
def find_for_piece(
    request: Request,
    session: SessionDep,
    background: BackgroundTasks,
    piece_id: int,
    mode: Annotated[str, Form()] = "",
):
    piece = get_or_404(session, InspirationPiece, piece_id)
    return start_search(request, background, piece, "search", mode)


@router.post("/products")
def add_product(
    session: SessionDep,
    url: Annotated[str, Form()],
    piece_id: Annotated[int | None, Form()] = None,
    back: Annotated[str, Form()] = "/shopping",
    match: Annotated[Match, Form()] = Match.SIMILAR,
    note: Annotated[str, Form()] = "",
    title: Annotated[str, Form()] = "",
    price: Annotated[float | None, Form(gt=0)] = None,
    pack_size: Annotated[int, Form(ge=1)] = 1,
    in_my_size: Annotated[str, Form()] = "",
    shipping: Annotated[float | None, Form(ge=0)] = None,
):
    """Track a product page. ``title``/``price`` are used when the shop blocks reading it
    (Allegro, Amazon and others): the price is recorded as entered by hand."""
    url = url.strip()
    duplicate = select(Product.id).where(Product.url == url, Product.piece_id == piece_id)
    if session.exec(duplicate).first():
        return redirect(back, "That product is already tracked here")
    product = Product(
        url=url,
        shop=shop_name(url),
        piece_id=piece_id,
        match=match,
        note=note,
        title=title,
        pack_size=pack_size,
        in_my_size={"yes": True, "no": False}.get(in_my_size),
        shipping_cost=shipping,
    )
    session.add(product)
    session.commit()
    refresh(session, [product])
    if product.last_error and price is not None:
        blocked = product.last_error
        record_price(session, product, PriceInfo(price, get_settings().currency))
        product.last_error = f"Price entered by hand; the shop blocks automatic checks ({blocked})"
        session.commit()
        return redirect(back)
    return redirect(back, product.last_error and f"Could not read the price: {product.last_error}")


@router.get("/products/{product_id}")
def show_product(request: Request, session: SessionDep, product_id: int):
    product = get_or_404(session, Product, product_id)
    return templates.TemplateResponse(request, "shopping/product.html", {"product": product})


@router.post("/products/{product_id}/refresh")
def refresh_one(session: SessionDep, product_id: int):
    product = get_or_404(session, Product, product_id)
    refresh(session, [product])
    return redirect(f"/shopping/products/{product_id}", product.last_error or None)


@router.post("/products/{product_id}/track")
def toggle_tracking(session: SessionDep, product_id: int):
    product = get_or_404(session, Product, product_id)
    product.tracked = not product.tracked
    session.commit()
    return redirect(f"/shopping/products/{product_id}")


@router.post("/products/{product_id}/delete")
def delete_product(session: SessionDep, product_id: int):
    product = get_or_404(session, Product, product_id)
    piece = product.piece
    session.delete(product)
    session.commit()
    return redirect(
        f"/inspirations/{piece.inspiration_id}#piece-{piece.id}" if piece else "/shopping"
    )


def gone_text(product: Product) -> str:
    best = best_offer(product.piece.base) if product.piece else None
    if best is None:
        return "Offer gone. There is no other one to buy"
    price = format_money(best.local_total, get_settings().currency)
    return f"Offer gone. Next best: {price} at {shop_label(best)}"


def offer_event(name: str, product: Product, text: str, undo: str = ""):
    """Tell the page an offer was turned down or restored."""
    detail = {"product": product.id, "piece": product.piece and product.piece.base.id, "text": text}
    if undo:
        detail["undo"] = {"url": f"/shopping/products/{product.id}/{undo}", "values": {}}
    return event(name, **detail)


@router.post("/products/{product_id}/reject")
def reject_product(
    request: Request, session: SessionDep, product_id: int, gone: Annotated[bool, Form()] = False
):
    """Not like the photo, or gone from the shop: hide the offer (it can be restored) and
    never offer that page for the piece again."""
    product = get_or_404(session, Product, product_id)
    if product.piece is not None:
        piece = product.piece.base
        if product.url not in piece.rejected:
            piece.rejected_urls = "\n".join([*piece.rejected, product.url])
            session.add(piece)
    product.photo_rejection = OWNER_GONE if gone else OWNER_REJECTED
    product.tracked = False
    session.add(product)
    session.commit()
    if from_htmx(request):
        text = gone_text(product) if gone else "Offer removed: not like the photo"
        return offer_event("rejected", product, text, "restore")
    back = f"/inspirations/{product.piece.inspiration_id}" if product.piece else "/shopping"
    return redirect(back_to(request, back))


@router.post("/products/{product_id}/restore")
def restore_product(request: Request, session: SessionDep, product_id: int):
    """Show an offer the photo check or the owner turned down (and track its price again)."""
    product = get_or_404(session, Product, product_id)
    product.photo_rejection, product.tracked = "", True
    if product.piece is not None:
        piece = product.piece.base
        piece.rejected_urls = "\n".join(url for url in piece.rejected if url != product.url)
        session.add(piece)
    session.add(product)
    session.commit()
    if from_htmx(request):
        return offer_event("restored", product, "Offer restored")
    return redirect(back_to(request, "/shopping"))
