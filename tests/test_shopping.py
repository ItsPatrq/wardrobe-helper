import json

import httpx
import pytest
from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import ai, config, pricing
from wardrobe.models import Category, Inspiration, InspirationPiece, PricePoint, Product
from wardrobe.pricing import PriceInfo, parse_price_page, to_number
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
        ("1,299", 1299.0),
        ("49,99", 49.99),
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
    assert "Real deals right now" in page and "−16%" in page  # below every earlier price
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
                    match="budget",
                    why="Same colour, slimmer leg",
                    price=159.0,
                    regular_price=199.0,
                    currency="PLN",
                ),
                ProductCandidate(
                    title="Bad",
                    shop="",
                    url="not-a-url",
                    match="similar",
                    why="",
                    price=None,
                    regular_price=None,
                    currency="",
                ),
            ],
            checked_sources=["Ceneo"],
        )
    )
    monkeypatch.setattr(ai, "get_ai", lambda: fake)

    client.post(f"/shopping/pieces/{piece.id}/find")
    product = session.exec(select(Product)).one()
    assert (product.piece_id, product.price, product.discount_percent) == (piece.id, 159.0, 20)
    assert (product.match, product.note) == ("budget", "Same colour, slimmer leg")
    page = client.get(f"/shopping/pieces/{piece.id}").text
    assert "Relaxed joggers" in page and "Same colour, slimmer leg" in page
    assert "Alternatives — not the original (1)" in page and "Not identified yet" in page
    look = client.get(f"/inspirations/{piece.inspiration_id}").text
    # Ceneo is not a US shop, so nothing required counts as covered.
    assert "Searched 0 of" in look and "no readable brand or logo" in look
    assert fake.calls[0]["schema"] is ProductSearch

    client.post(f"/shopping/pieces/{piece.id}/find")  # same URL again is not duplicated
    assert len(session.exec(select(Product)).all()) == 1


def test_tracked_link_can_be_labelled(client, session, piece, shop_server):
    client.post(
        "/shopping/products",
        data={"url": "https://shop.example/samba", "piece_id": piece.id, "match": "exact",
              "note": "Same model", "back": f"/shopping/pieces/{piece.id}"},
    )  # fmt: skip
    product = session.exec(select(Product)).one()
    assert (product.match, product.note, product.price) == ("exact", "Same model", 449.99)
    assert 'name="match"' in client.get(f"/shopping/pieces/{piece.id}").text


def test_price_entered_by_hand_when_the_shop_blocks_checks(client, session, piece, shop_server):
    back = f"/shopping/pieces/{piece.id}"
    response = client.post(
        "/shopping/products",
        data={"url": "https://shop.example/blocked", "piece_id": piece.id, "back": back,
              "title": "Olive cargo shorts", "price": "99.99"},
        follow_redirects=False,
    )  # fmt: skip
    assert response.headers["location"] == back  # no error banner
    product = session.exec(select(Product)).one()
    assert (product.title, product.price, product.currency) == ("Olive cargo shorts", 99.99, "USD")
    assert len(product.history) == 1 and product.last_error.startswith("Price entered by hand")
    assert "Olive cargo shorts" in client.get(back).text


def test_same_page_can_be_offered_for_pieces_of_different_looks(client, session, shop_server):
    looks = [Inspiration(photo=f"inspirations/{n}.jpg", pieces=[InspirationPiece(name="Socks")])
             for n in "ab"]  # fmt: skip
    session.add_all(looks)
    session.commit()
    url = "https://shop.example/samba"
    for look in looks:
        piece_id = look.pieces[0].id
        client.post("/shopping/products", data={"url": url, "piece_id": piece_id})
    data = {"url": url, "piece_id": looks[0].pieces[0].id, "back": "/shopping"}
    again = client.post("/shopping/products", data=data, follow_redirects=False)
    assert "already+tracked+here" in again.headers["location"]
    rows = session.exec(select(Product).where(Product.url == url)).all()
    assert sorted(p.piece_id for p in rows) == sorted(look.pieces[0].id for look in looks)
    assert all(p.price == 449.99 for p in rows)


def test_old_databases_lose_the_unique_url_rule(tmp_path):
    from sqlalchemy import create_engine, text

    from wardrobe.db import drop_unique_product_url

    engine = create_engine(f"sqlite:///{tmp_path / 'old.sqlite3'}")
    with engine.begin() as c:
        old_table = (
            "CREATE TABLE product (\n\tid INTEGER NOT NULL, \n\turl VARCHAR NOT NULL, "
            "\n\tpiece_id INTEGER, \n\tPRIMARY KEY (id), \n\tUNIQUE (url), "
            "\n\tFOREIGN KEY(piece_id) REFERENCES product (id)\n)"  # as SQLAlchemy writes it
        )
        c.execute(text(old_table))
        c.execute(text("INSERT INTO product (id, url) VALUES (1, 'https://a')"))
    drop_unique_product_url(engine)
    drop_unique_product_url(engine)  # second run is a no-op
    with engine.begin() as c:
        c.execute(text("INSERT INTO product (id, url) VALUES (2, 'https://a')"))
        assert c.execute(text("SELECT count(*) FROM product")).scalar() == 2
        sql = c.execute(text("SELECT sql FROM sqlite_master WHERE name = 'product'")).scalar()
    assert "UNIQUE" not in sql


def test_double_encoded_titles_are_cleaned():
    page = (
        '<meta property="og:title" content="Arrival 5&amp;quot; Shorts">'
        '<meta property="product:price:amount" content="17">'
    )
    assert parse_price_page(page).title == 'Arrival 5" Shorts'


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Najniższa cena w okresie 30 dni przed obniżką:187,00 zł", 187.0),
        ("Najniższa cena z 30 dni przed obniżką: 92,65 zł (-7%)", 92.65),
        ("Najniższa cena towaru w okresie 30 dni przed wprowadzeniem obniżki:99,99 zł", 99.99),
        ("Lowest price in the last 30 days: £1,299.00", 1299.0),
        ("Niedrigster Preis der letzten 30 Tage: 39,99 €", 39.99),
        ("Free delivery over 30 zł", None),
    ],
)
def test_omnibus_price(text, expected):
    assert pricing.omnibus_price(text) == expected


def promo_page(price, regular, lowest_30d) -> str:
    note = f"<p>Najniższa cena z 30 dni przed obniżką: {lowest_30d} zł</p>" if lowest_30d else ""
    return product_page(price, regular=regular).replace("</head>", f"</head><body>{note}</body>")


def track(session, html) -> Product:
    product = Product(url="https://shop.example/tee", tracked=True)
    session.add(product)
    session.commit()
    pricing.record_price(session, product, parse_price_page(html), verified=True)
    session.commit()
    return product


def test_real_discount_is_below_the_shops_30_day_lowest(client, session):
    product = track(session, promo_page("86,13", "119.00", "92,65"))
    assert (product.lowest_30d, product.discount_percent, product.promo) == (92.65, 28, "real")
    page = client.get("/shopping").text
    assert "Real deals right now" in page and "real deal" in page


def test_raised_regular_price_is_not_a_real_discount(client, session):
    product = track(session, promo_page("77,00", "119.00", "71,00"))
    assert (product.discount_percent, product.promo) == (35, "inflated")
    page = client.get("/shopping").text
    assert "not a real discount" in page and "Real deals right now" not in page


def test_without_a_stated_30_day_lowest_own_history_decides(session, shop_server):
    product = track(session, product_page("449.99"))
    assert product.promo == ""  # nothing to compare with yet
    shop_server["https://shop.example/tee"] = "379.00"
    pricing.refresh(session, [product])
    assert (product.own_low_30d, product.promo) == (449.99, "real")


def test_a_price_reported_by_a_search_is_not_history(session, shop_server):
    """An AI search's price is not evidence: a lower page price is not a 'real deal'."""
    product = Product(url="https://shop.example/tee", tracked=True)
    session.add(product)
    session.commit()
    pricing.record_price(session, product, PriceInfo(732.53, "PLN"))  # what the search said
    session.commit()
    shop_server["https://shop.example/tee"] = "579.00"
    pricing.refresh(session, [product])
    assert (product.price, product.own_low_30d, product.promo) == (579.0, None, "")


def test_automatic_checks_run_only_when_due(client, session, shop_server, monkeypatch):
    assert pricing.start_auto_checks(0) is None
    assert pricing.check_prices_if_due(12) == []  # nothing tracked
    product = track(session, product_page("449.99"))
    assert not pricing.due_products(session, 12)  # just checked
    product.last_checked = product.last_checked.replace(year=2000)
    session.commit()
    shop_server["https://shop.example/tee"] = "379.00"
    assert [p.id for p in pricing.check_prices_if_due(12)] == [product.id]


def test_offer_without_shop_photo_shows_the_piece_photo(client, session):
    inspiration = Inspiration(photo="inspirations/look.jpg")
    session.add(inspiration)
    session.commit()
    piece = InspirationPiece(
        inspiration_id=inspiration.id, name="Grey tights", crop="pieces/tights.jpg"
    )
    session.add(piece)
    session.commit()
    found = Product(url="https://blocked.example/t", shop="Zalando", piece_id=piece.id)
    loose = Product(url="https://blocked.example/u", shop="H&M")
    session.add_all([found, loose])
    session.commit()
    page = client.get(f"/inspirations/{inspiration.id}").text
    assert 'src="/media/pieces/tights.jpg"' in page and "Zalando · no shop photo" in page
    page = client.get(f"/shopping/products/{loose.id}").text
    assert '<span class="noimg-shop">H&amp;M</span>' in page
