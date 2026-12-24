import httpx
import pytest
from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import ai, cli, pricing, shopping
from wardrobe.models import Category, Inspiration, InspirationPiece, Match, Product
from wardrobe.shopping import ProductCandidate, ProductSearch
from wardrobe.shops import Shop, check_link

PAGE = (
    '<meta property="product:price:amount" content="{price}">'
    '<meta property="product:price:currency" content="PLN">'
)


@pytest.fixture
def poland(monkeypatch, ai_on):
    monkeypatch.setenv("WARDROBE_COUNTRY", "PL")


@pytest.fixture
def piece(session, poland):
    insp = Inspiration(photo="inspirations/x.jpg", pieces=[InspirationPiece(
        name="Stüssy boxer briefs", category=Category.OTHER, brand_guess="Stüssy")])  # fmt: skip
    session.add(insp)
    session.commit()
    return insp.pieces[0]


def shops(pages: dict[str, tuple[int, str]]):
    """Fake shop pages for price checks: url -> (status, html)."""

    def handler(request):
        status, html = pages.get(str(request.url), (403, ""))
        return httpx.Response(status, text=html)

    return lambda *args: httpx.Client(transport=httpx.MockTransport(handler))


def candidate(url, match="exact", price=100.0, pack_size=1):
    return ProductCandidate(title=url, shop="", url=url, match=match, why="", price=price,
                            regular_price=None, currency="PLN", pack_size=pack_size)  # fmt: skip


def test_thorough_search_requires_every_configured_shop(piece):
    prompts = shopping.search_prompts(piece, shopping.THOROUGH, lookalike_ceiling=False)
    assert len(prompts) == 3  # run side by side: one search over everything is too slow
    assert "- Street-Zone (" in prompts[1] and "- Street-Zone (" not in prompts[0]
    prompt = "\n".join(prompts)
    for name in ["Ceneo (www.ceneo.pl", "Pepper (www.pepper.pl", "Street-Zone", "Allegro",
                 "Amazon (www.amazon.pl", "Amazon DE", "Amazon GB", "Vinted",
                 "Modivo (modivo.pl"]:  # fmt: skip
        assert name in prompt
    assert "price per item" in prompt and "checked_sources" in prompt
    assert "Return up to 6" in prompt and "every name in 'Also called'" in prompt


def test_quick_search_covers_comparison_sites_marketplaces_and_favourites(client, piece):
    client.post("/profile", data={"favourite_shops": "Zara, Reserved"})
    prompt = shopping.search_prompt(piece, shopping.QUICK)
    for name in ["Ceneo", "Google Shopping", "Pepper", "Allegro", "Amazon DE", "Vinted",
                 "Zara", "Reserved"]:  # fmt: skip
        assert f"- {name} (" in prompt
    assert "- Street-Zone (" not in prompt and "Return up to 5" in prompt


def test_found_prices_are_checked_on_the_page(client, session, piece, monkeypatch):
    monkeypatch.setattr(pricing, "http_client", shops({
        "https://street-zone.pl/one": (200, PAGE.format(price="129.00")),  # AI said 100
        "https://made-up.pl/x": (404, ""),
    }))  # fmt: skip
    found = ProductSearch(
        products=[candidate("https://street-zone.pl/one"), candidate("https://made-up.pl/x"),
                  candidate("https://allegro.pl/blocked", "budget", 40.0),
                  candidate("https://eu.stussy.com/3pack", price=203.0, pack_size=3)],
        checked_sources=["Ceneo", "Street-Zone", "Allegro"],
    )  # fmt: skip
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(answer=found))
    client.post(f"/shopping/pieces/{piece.id}/find")
    products = {p.url: p for p in session.exec(select(Product))}
    assert "https://made-up.pl/x" not in products  # page does not exist: dropped
    real = products["https://street-zone.pl/one"]
    assert (real.price, real.verified) == (129.0, True)  # the page wins over the AI
    assert products["https://allegro.pl/blocked"].verified is False
    assert products["https://eu.stussy.com/3pack"].unit_price == 67.67

    session.refresh(piece)
    assert piece.sources_checked == "Ceneo, Street-Zone, Allegro"
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    # a quick search must cover comparison sites, marketplaces and deals; Street-Zone is extra
    assert "Searched 2 of" in page and "not covered:" in page and "Pepper" in page
    assert "✓ price checked" in page and "shop blocks checks" in page
    assert "3 pcs · 67.67 PLN each" in page


def test_a_thorough_search_merges_its_parts_and_survives_a_failed_one(session, piece):
    from wardrobe.ai import AIError

    answers = dict(zip("abc", [
        ProductSearch(products=[ProductCandidate(title="A", shop="", url="https://a.pl/1",
                      match="similar", why="", price=10.0, regular_price=None, currency="PLN")],
                      checked_sources=["Ceneo"], search_terms=["crochet tank"]),
        AIError("timed out"),
        ProductSearch(products=[], checked_sources=["Vinted"], search_terms=["crochet tank"]),
    ], strict=True))  # fmt: skip

    class Parts:
        def extract(self, schema, prompt, **kwargs):
            answer = answers[prompt]
            if isinstance(answer, Exception):
                raise answer
            return answer

    result = shopping.run_search(["a", "b", "c"], Parts(), None, shopping.THOROUGH)
    assert [p.url for p in result.products] == ["https://a.pl/1"]
    assert result.checked_sources == ["Ceneo", "Vinted"] and result.search_terms == ["crochet tank"]


def test_a_search_cut_off_by_the_plan_limit_fails_so_it_is_repeated(piece):
    from wardrobe.ai import LimitReached

    class Parts:
        def extract(self, schema, prompt, **kwargs):
            if prompt == "b":
                raise LimitReached("You've hit your 5-hour limit")
            return ProductSearch(products=[], checked_sources=["Ceneo"])

    with pytest.raises(LimitReached):
        shopping.run_search(["a", "b"], Parts(), None, shopping.QUICK)


def test_lookalikes_must_be_much_cheaper(client, session, piece, monkeypatch):
    session.add(Product(url="https://street-zone.pl/one", piece_id=piece.id, price=129.0,
                        currency="PLN", match=Match.EXACT))  # fmt: skip
    session.commit()
    fake = FakeAI(answer=ProductSearch(products=[candidate("https://x.pl/dupe", "similar", 39.0)],
                                       checked_sources=["Allegro"]))  # fmt: skip
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    response = client.post(f"/shopping/pieces/{piece.id}/lookalikes", follow_redirects=False)
    assert response.headers["location"] == f"/inspirations/{piece.inspiration_id}#piece-{piece.id}"
    assert "at most 64.50 PLN per item" in fake.calls[0]["instructions"]
    dupe = session.exec(select(Product).where(Product.url == "https://x.pl/dupe")).one()
    assert dupe.match == Match.BUDGET
    assert "cheaper lookalike" in client.get(f"/inspirations/{piece.inspiration_id}").text


def test_check_link_spots_broken_search_pages():
    def handler(request):
        if "home" in str(request.url):
            return httpx.Response(302, headers={"location": "https://shop.example/"})
        if "missing" in str(request.url):
            return httpx.Response(404)
        if "blocked" in str(request.url):
            return httpx.Response(403)
        return httpx.Response(200, text="Results for stussy")

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    results = {
        kind: check_link(Shop(kind, f"https://shop.example/{kind}?q={{query}}"), "stussy", client)
        for kind in ["good", "home", "missing", "blocked"]
    }
    assert [results[k].ok for k in ["good", "home", "missing", "blocked"]] == [
        True,
        False,
        False,
        True,
    ]
    assert "home page" in results["home"].detail and "403" in results["blocked"].detail
    assert results["blocked"].verified is False and results["good"].verified is True


def test_check_shops_command_reports_and_fails(monkeypatch, capsys, poland):
    monkeypatch.setattr(pricing, "http_client", lambda *a: httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(404))))  # fmt: skip
    with pytest.raises(SystemExit) as exit_:
        cli.main(["check-shops"])
    assert exit_.value.code == 1
    out = capsys.readouterr().out
    assert "BAD  Ceneo" in out and "unverified search link(s) for PL" in out


def zara_client():
    def handler(request: httpx.Request) -> httpx.Response:
        if "ajax" not in request.url.params:  # the offer's photo
            return httpx.Response(404)
        if "p05536651" in request.url.path:  # discontinued: Zara would open its search
            return httpx.Response(410, json={"searchTerm": "sweter"})
        if "p03166306" in request.url.path:  # sometimes a 200 search page instead
            return httpx.Response(200, json={"searchTerm": "koszula"})
        product = {"name": "SWETER W PASKI", "detail": {"colors": [{"price": 21900, "xmedia": [
            {"url": "https://static.zara.net/a.jpg?ts=1&w={width}"}]}]}}  # fmt: skip
        return httpx.Response(200, json={"product": product})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_zara_reads_product_json():
    url = "https://www.zara.com/pl/pl/sweter-p09598337.html?v1=5"
    info = pricing.fetch_price(url, zara_client())
    assert (info.title, info.price, info.currency) == ("SWETER W PASKI", 219.0, "PLN")
    assert info.image_url == "https://static.zara.net/a.jpg?ts=1"


def test_discontinued_zara_product_is_dropped(session, piece, monkeypatch):
    monkeypatch.setattr(pricing, "http_client", lambda *args: zara_client())
    gone = Product(url="https://www.zara.com/pl/pl/sweter-p05536651.html", piece_id=piece.id)
    live = Product(url="https://www.zara.com/pl/pl/sweter-p09598337.html", piece_id=piece.id)
    search = Product(url="https://www.zara.com/pl/pl/koszula-p03166306.html", piece_id=piece.id)
    session.add_all([gone, live, search])
    session.commit()
    pricing.refresh(session, [gone, live, search], drop_missing=True)
    assert [p.url for p in session.exec(select(Product)).all()] == [live.url]
    assert live.verified and live.price == 219.0


def test_price_check_reads_the_stated_gender():
    from wardrobe.models import Gender

    page = ('<script type="application/ld+json">{"@type": "Product", "name": "Sweter", '
            '"audience": {"@type": "PeopleAudience", "suggestedGender": "female"}, '
            '"offers": {"price": "99", "priceCurrency": "PLN"}}</script>')  # fmt: skip
    info = pricing.parse_price_page(page)
    product = Product(url="https://a.pl/1")
    product.id = 1
    pricing.record_price(FakeSession(), product, info)
    assert product.gender == Gender.WOMEN


class FakeSession:
    def add(self, obj):
        pass

    def get(self, model, key):
        return None
