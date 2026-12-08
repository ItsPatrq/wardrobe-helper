"""Shopping: where to buy inspiration pieces, and price tracking for products."""

from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Form, Request
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe import look
from wardrobe.catalogue import current_deals
from wardrobe.config import get_settings
from wardrobe.models import InspirationPiece, Match, Product
from wardrobe.pricing import PriceInfo, record_price, refresh, refresh_all, shop_name
from wardrobe.shops import shop_links
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/shopping", tags=["shopping"])


@router.get("")
def overview(request: Request, session: SessionDep, error: str = ""):
    products = session.exec(
        select(Product).order_by(col(Product.tracked).desc(), col(Product.created_at).desc())
    ).all()
    return templates.TemplateResponse(
        request,
        "shopping/overview.html",
        {"products": products, "deals": current_deals(session), "error": error},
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
            "links": shop_links(piece.search_query or piece.name, piece.search_query_local),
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


def back_to(request: Request, fallback: str) -> str:
    """The page the request came from (same site only), else ``fallback``."""
    referer = urlparse(request.headers.get("referer", ""))
    if referer.netloc == request.url.netloc and referer.path.startswith("/"):
        return referer.path + (f"?{referer.query}" if referer.query else "")
    return fallback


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
    session.delete(get_or_404(session, Product, product_id))
    session.commit()
    return redirect("/shopping")


@router.post("/products/{product_id}/reject")
def reject_product(request: Request, session: SessionDep, product_id: int):
    """Not like the photo: remove the offer and never offer that page for the piece again."""
    product = get_or_404(session, Product, product_id)
    if product.piece is not None:
        piece = product.piece.base
        if product.url not in piece.rejected:
            piece.rejected_urls = "\n".join([*piece.rejected, product.url])
            session.add(piece)
    back = f"/inspirations/{product.piece.inspiration_id}" if product.piece else "/shopping"
    session.delete(product)
    session.commit()
    return redirect(back_to(request, back))


@router.post("/products/{product_id}/restore")
def restore_product(request: Request, session: SessionDep, product_id: int):
    """Show an offer the photo check turned down after all (and track its price again)."""
    product = get_or_404(session, Product, product_id)
    product.photo_rejection, product.tracked = "", True
    session.add(product)
    session.commit()
    return redirect(back_to(request, "/shopping"))
