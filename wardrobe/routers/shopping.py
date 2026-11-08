"""Shopping: where to buy inspiration pieces, and price tracking for products."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.ai import AIError
from wardrobe.models import InspirationPiece, Product
from wardrobe.pricing import http_client, refresh_all, refresh_product, shop_name
from wardrobe.shopping import find_products
from wardrobe.shops import shop_links
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/shopping", tags=["shopping"])


@router.get("")
def overview(request: Request, session: SessionDep, error: str = ""):
    products = session.exec(
        select(Product)
        .options(selectinload(Product.history))
        .order_by(col(Product.tracked).desc(), col(Product.created_at).desc())
    ).all()
    deals = [p for p in products if p.tracked and p.discount_percent]
    return templates.TemplateResponse(
        request,
        "shopping/overview.html",
        {"products": products, "deals": deals, "error": error},
    )


@router.post("/refresh")
def refresh_everything(session: SessionDep):
    refresh_all(session)
    return redirect("/shopping")


@router.get("/pieces/{piece_id}")
def piece_shopping(request: Request, session: SessionDep, piece_id: int, error: str = ""):
    piece = get_or_404(session, InspirationPiece, piece_id)
    products = session.exec(select(Product).where(Product.piece_id == piece_id)).all()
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


@router.post("/pieces/{piece_id}/find")
def find_for_piece(session: SessionDep, piece_id: int):
    piece = get_or_404(session, InspirationPiece, piece_id)
    error = None
    if ai := ai_module.get_ai():
        try:
            find_products(session, piece, ai)
        except AIError as exc:
            error = str(exc)
    return redirect(f"/shopping/pieces/{piece_id}", error)


@router.post("/products")
def add_product(
    session: SessionDep,
    url: Annotated[str, Form()],
    piece_id: Annotated[int | None, Form()] = None,
    back: Annotated[str, Form()] = "/shopping",
):
    url = url.strip()
    if not back.startswith("/") or back.startswith("//"):
        back = "/shopping"
    product = Product(url=url, shop=shop_name(url), piece_id=piece_id)
    session.add(product)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return redirect(back, "That product is already tracked")
    with http_client() as client:
        refresh_product(session, product, client)
    session.commit()
    return redirect(back, product.last_error and f"Could not read the price: {product.last_error}")


@router.get("/products/{product_id}")
def show_product(request: Request, session: SessionDep, product_id: int):
    product = get_or_404(session, Product, product_id)
    return templates.TemplateResponse(request, "shopping/product.html", {"product": product})


@router.post("/products/{product_id}/refresh")
def refresh_one(session: SessionDep, product_id: int):
    product = get_or_404(session, Product, product_id)
    with http_client() as client:
        refresh_product(session, product, client)
    session.commit()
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
