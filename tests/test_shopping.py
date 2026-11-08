import json

import httpx
import pytest
from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import ai, config, pricing
from wardrobe.models import Category, Inspiration, InspirationPiece, PricePoint, Product
from wardrobe.pricing import parse_price_page, to_number
from wardrobe.routers import shopping as shopping_router
from wardrobe.shopping import ProductCandidate, ProductSearch
from wardrobe.shops import shop_links, shops_for


def product_page(price, currency="PLN", name="Samba OG", regular=None) -> str:
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "BreadcrumbList"},
            {
                "@type": ["Product"],
                "name": name,
                "image": ["https://img.example/samba.jpg"],
                "offers": [{"@type": "Offer", "price": price, "priceCurrency": currency}],
            },
        ],
    }
    extra = (
        f'<meta property="product:original_price:amount" content="{regular}">' if regular else ""
    )
    script = f'<script type="application/ld+json">{json.dumps(data)}</script>'
    return f"<html><head>{script}{extra}</head></html>"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (199, 199.0),
        ("199.99", 199.99),
        ("1 299,00 zł", 1299.0),
        ("1,299.00", 1299.0),
        ("1.299,50", 1299.5),
        ("", None),
        (None, None),
    ],
)
def test_to_number(raw, expected):
    assert to_number(raw) == expected


def test_parse_json_ld_and_meta_fallback():
    info = parse_price_page(product_page("449,99", regular="599.00"))
    assert (info.price, info.currency, info.regular_price) == (449.99, "PLN", 599.0)
    assert info.title == "Samba OG" and info.image_url.endswith("samba.jpg")

    html = (
        '<meta property="product:price:amount" content="89.00">'
        '<meta property="product:price:currency" content="EUR">'
        '<meta property="og:title" content="Cap">'
    )
    info = parse_price_page(html)
    assert (info.price, info.currency, info.title) == (89.0, "EUR", "Cap")
    assert parse_price_page("<html>no price</html>") is None


def test_shop_links_follow_country_and_custom_shops(tmp_path, monkeypatch):
    monkeypatch.setenv("WARDROBE_COUNTRY", "PL")
    config.get_settings.cache_clear()
    links = shop_links("grey sweatpants", "szare spodnie dresowe")
    by_name = {link.shop.name: link for link in links}
    assert "szare+spodnie+dresowe" in by_name["Zalando"].url
    assert "grey+sweatpants" in by_name["Google Shopping"].url
    assert "Nordstrom" not in by_name

    custom = tmp_path / "shops.json"
    custom.write_text(
        json.dumps(
            [
                {
                    "name": "Zalando",
                    "search_url": "https://z.example/?s={query}",
                    "countries": ["PL"],
                },
                {
                    "name": "Local Store",
                    "search_url": "https://l.example/{query}",
                    "countries": ["PL"],
                },
            ]
        )
    )
    names = [s.name for s in shops_for("PL", custom)]
    assert names.count("Zalando") == 1 and "Local Store" in names
    assert shops_for("PL", custom)[-2].search_url.startswith("https://z.example")


@pytest.fixture
def shop_server(monkeypatch):
    """Fake shop: serves product pages whose price can be changed by the test."""
    prices = {"https://shop.example/samba": "449.99"}

    def handler(request: httpx.Request) -> httpx.Response:
        price = prices.get(str(request.url))
        if price is None:
            return httpx.Response(404)
        return httpx.Response(200, text=product_page(price))

    def client():
        return httpx.Client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(pricing, "http_client", client)
    monkeypatch.setattr(shopping_router, "http_client", client)
    return prices


def test_track_url_and_detect_price_drop(client, session, shop_server):
    response = client.post(
        "/shopping/products", data={"url": "https://shop.example/samba"}, follow_redirects=False
    )
    assert response.headers["location"] == "/shopping"
    product = session.exec(select(Product)).one()
    assert (product.title, product.price, product.shop) == ("Samba OG", 449.99, "shop.example")

    shop_server["https://shop.example/samba"] = "379.00"
    dropped = pricing.refresh_all(session)
    assert [p.id for p in dropped] == [product.id]
    session.refresh(product)
    assert (product.price, product.lowest_price, product.discount_percent) == (379.0, 379.0, 16)
    assert len(session.exec(select(PricePoint)).all()) == 2

    page = client.get("/shopping").text
    assert "Deals right now" in page and "−16%" in page
    assert "<polyline" in client.get(f"/shopping/products/{product.id}").text

    duplicate = client.post(
        "/shopping/products", data={"url": "https://shop.example/samba"}, follow_redirects=False
    )
    assert "already+tracked" in duplicate.headers["location"]


def test_unreadable_product_keeps_error(client, session, shop_server):
    response = client.post(
        "/shopping/products", data={"url": "https://shop.example/missing"}, follow_redirects=False
    )
    assert "Could+not+read+the+price" in response.headers["location"]
    product = session.exec(select(Product)).one()
    assert "404" in product.last_error

    client.post(f"/shopping/products/{product.id}/track")
    session.refresh(product)
    assert not product.tracked
    client.post(f"/shopping/products/{product.id}/delete")
    assert session.exec(select(Product)).first() is None


@pytest.fixture
def piece(session):
    insp = Inspiration(photo="inspirations/x.jpg")
    insp.pieces = [
        InspirationPiece(
            name="Grey wide-leg sweatpants",
            category=Category.BOTTOM,
            search_query="grey wide leg sweatpants",
            search_query_local="szare spodnie dresowe",
        )
    ]
    session.add(insp)
    session.commit()
    return insp.pieces[0]


def test_piece_page_lists_shop_links(client, piece):
    page = client.get(f"/shopping/pieces/{piece.id}").text
    assert "Google Shopping" in page and "grey+wide+leg+sweatpants" in page


def test_find_products_with_ai(client, session, piece, monkeypatch):
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    config.get_settings.cache_clear()
    fake = FakeAI(
        answer=ProductSearch(
            products=[
                ProductCandidate(
                    title="Relaxed joggers",
                    shop="Zalando",
                    url="https://zalando.pl/j",
                    price=159.0,
                    regular_price=199.0,
                    currency="PLN",
                ),
                ProductCandidate(
                    title="Bad",
                    shop="",
                    url="not-a-url",
                    price=None,
                    regular_price=None,
                    currency="",
                ),
            ]
        )
    )
    monkeypatch.setattr(ai, "get_ai", lambda: fake)

    client.post(f"/shopping/pieces/{piece.id}/find")
    product = session.exec(select(Product)).one()
    assert (product.piece_id, product.price, product.discount_percent) == (piece.id, 159.0, 20)
    assert "Relaxed joggers" in client.get(f"/shopping/pieces/{piece.id}").text
    assert "Find matching products with AI" in client.get(f"/shopping/pieces/{piece.id}").text
    assert fake.calls[0]["schema"] is ProductSearch

    client.post(f"/shopping/pieces/{piece.id}/find")  # same URL again is not duplicated
    assert len(session.exec(select(Product)).all()) == 1
