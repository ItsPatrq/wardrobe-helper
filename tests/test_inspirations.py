from types import SimpleNamespace

import pytest
from sqlmodel import select

from tests.helpers import FakeAI, png_bytes
from wardrobe import ai, config, shopping
from wardrobe.ai import AIError
from wardrobe.inspirations import Box, DetectedPiece, LookAnalysis
from wardrobe.models import Category, Inspiration, InspirationPiece, Item, Product
from wardrobe.shopping import ProductCandidate, ProductSearch
from wardrobe.storage import media_file


def search_parts() -> int:
    """A product search runs as one call per kind of source (side by side)."""
    return len(shopping.source_groups(shopping.QUICK))


ANALYSIS = LookAnalysis(
    title="Sporty casual",
    summary="Relaxed grey sweatpants balanced by a crisp white tee.",
    style_tags=["athleisure", "minimal"],
    pieces=[
        DetectedPiece(
            category=Category.HEADWEAR,
            name="Navy New York Yankees baseball cap",
            color="navy blue",
            material="cotton twill",
            fit="curved brim",
            details="white NY logo",
            brand_guess="New Era",
            search_query="new era yankees cap navy",
            search_query_local="czapka new era yankees granatowa",
            box=Box(left=0.5, top=0.25, right=0.65, bottom=0.32),
        ),
        DetectedPiece(
            category=Category.BOTTOM,
            name="Grey wide-leg sweatpants",
            color="heather grey",
            material="cotton fleece",
            fit="wide-leg",
            details="straight hem",
            brand_guess="",
            search_query="grey wide leg sweatpants men",
            search_query_local="szare szerokie spodnie dresowe męskie",
            box=None,
        ),
    ],
)


SEARCH = ProductSearch(
    products=[
        ProductCandidate(
            title="New Era 9FORTY NY Yankees navy",
            shop="Zalando",
            url="https://zalando.pl/cap",
            match="exact",
            why="Same cap",
            price=139.0,
            regular_price=None,
            currency="PLN",
            image_url="",
        ),
        ProductCandidate(
            title="Navy baseball cap",
            shop="Pepco",
            url="https://pepco.pl/cap",
            match="budget",
            why="Plain, no logo",
            price=19.99,
            regular_price=None,
            currency="PLN",
            image_url="",
        ),
        ProductCandidate(
            title="Used Yankees cap",
            shop="Vinted",
            url="https://vinted.pl/cap",
            match="second-hand",
            why="Worn, same model",
            price=None,
            regular_price=None,
            currency="PLN",
            image_url="",
        ),
    ],
    checked_sources=["Ceneo", "Allegro", "Zalando"],
)


@pytest.fixture
def fake_ai(monkeypatch, ai_on):
    def search(prompt):  # only the cap can be found in shops
        nothing = ProductSearch(products=[], checked_sources=["Ceneo"])
        return SEARCH if "Yankees" in prompt else nothing

    fake = FakeAI(answer={LookAnalysis: ANALYSIS, ProductSearch: search})
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    return fake


def upload(client, **data):
    return client.post(
        "/inspirations",
        data=data,
        files={"photo": ("look.png", png_bytes((300, 600)), "image/png")},
        follow_redirects=False,
    )


def inspiration_id(response) -> int:
    return int(response.headers["location"].split("?")[0].rsplit("/", 1)[1])


def test_upload_without_ai_and_add_piece_manually(client, session):
    response = upload(client, source="@someone")
    insp_id = inspiration_id(response)
    assert "Enable an AI provider" in client.get(f"/inspirations/{insp_id}").text

    client.post(f"/inspirations/{insp_id}/pieces", data={"name": "White tee", "category": "top"})
    piece = session.exec(select(InspirationPiece)).first()
    assert piece.name == "White tee"


def test_upload_analyses_with_ai(client, session, fake_ai):
    response = upload(client)
    insp = session.get(Inspiration, inspiration_id(response))
    assert insp.title == "Sporty casual"
    assert insp.style_tag_list == ["athleisure", "minimal"]
    cap, pants = insp.pieces
    assert cap.search_query_local.startswith("czapka")
    assert cap.crop and media_file(cap.crop).exists()
    assert pants.crop is None
    assert fake_ai.calls[0]["images"] == [media_file(insp.photo)]

    assert insp.status == "done" and insp.status_detail == ""

    # Shop the look: every piece was searched.
    assert len(fake_ai.searches) == 1 + 2 * search_parts()
    budget, used = cap.cheapest, cap.offers("second-hand")[0]
    assert (budget.title, budget.price) == ("Navy baseball cap", 19.99)
    assert [p.title for p in cap.offers()] == [
        "Navy baseball cap",
        "New Era 9FORTY NY Yankees navy",
        "Used Yankees cap",
    ]
    assert cap.cheapest_new is budget and used.price is None
    assert pants.products == []

    page = client.get(f"/inspirations/{insp.id}").text
    assert "Navy New York Yankees baseball cap" in page
    assert "Re-analyse" in page and "Search shops again" in page
    title = page.split("<title>", 1)[1].split("</title>", 1)[0]
    assert "<script" not in title and page.count("/static/look.js") == 1
    # The original (1:1) comes first and is spotlit; alternatives follow, marked secondary.
    original_at = page.index("The original · 1:1 item")
    assert page.index("Cheapest original") > original_at
    alternatives_at = page.index("Alternatives, not the original (2)")
    assert alternatives_at > page.index("Cheapest original")
    assert page.index("Best buy</span>") > alternatives_at
    assert 'class="alternatives">' in page  # collapsed: an original exists
    assert "original 139.00 PLN" in page  # named beside the best buy
    assert "Pants" not in page and "Original not identified" in page  # sweatpants: no original
    assert "Plain, no logo" in page and "19.99 PLN" in page


def test_reanalyse_replaces_pieces_and_crops(client, session, fake_ai):
    insp_id = inspiration_id(upload(client))
    old_crop = session.get(Inspiration, insp_id).pieces[0].crop
    client.post(f"/inspirations/{insp_id}/analyze")
    session.expire_all()
    pieces = session.get(Inspiration, insp_id).pieces
    assert len(pieces) == 2
    assert not media_file(old_crop).exists()


def test_ai_error_is_shown(client, session, monkeypatch, ai_on):
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(error=AIError("quota exceeded")))
    insp_id = inspiration_id(upload(client))
    assert session.get(Inspiration, insp_id).status == "failed"
    page = client.get(f"/inspirations/{insp_id}").text
    assert "The AI did not answer" in page and "quota exceeded" in page and "Try again" in page


def test_product_search_errors_do_not_stop_the_look(client, session, monkeypatch, ai_on):
    class HalfBroken(FakeAI):
        def extract(self, schema, *args, **kwargs):
            if schema is ProductSearch:
                raise AIError("search quota exceeded")
            return ANALYSIS

    monkeypatch.setattr(ai, "get_ai", lambda: HalfBroken())
    insp = session.get(Inspiration, inspiration_id(upload(client)))
    assert insp.status == "done" and len(insp.pieces) == 2
    assert "search quota exceeded" in insp.status_detail
    assert "Some searches failed" in client.get(f"/inspirations/{insp.id}").text


def test_shop_again_and_totals(client, session, fake_ai):
    insp_id = inspiration_id(upload(client))
    session.add(
        Product(url="https://x.pl/pants", piece_id=session.get(Inspiration, insp_id).pieces[1].id,
                price=99.0, currency="PLN", match="similar")
    )  # fmt: skip
    session.commit()
    client.post(f"/inspirations/{insp_id}/shop")
    assert len(fake_ai.searches) == 1 + 4 * search_parts()  # analysis, 2 pieces twice
    page = client.get(f"/inspirations/{insp_id}").text
    assert (
        "for the originals (1 of 2 found)" in page and "139.00 PLN" in page
    )  # only the cap has one
    assert "for all 2 pieces" in page and "118.99 PLN" in page  # 19.99 + 99
    assert "originals <span" in client.get("/inspirations").text
    assert '<details class="alternatives" open>' in page  # sweatpants: no original


def test_carousel_import_lists_the_post(client, session, monkeypatch):
    ids = []

    def fake_import(session, url, notes, every_photo):
        from wardrobe.inspirations import add_inspiration

        looks = [add_inspiration(session, "inspirations/x.jpg", url) for _ in range(2)]
        ids.extend(look.id for look in looks)
        return looks

    monkeypatch.setattr("wardrobe.routers.inspirations.import_from_url", fake_import)
    url = "https://www.instagram.com/p/X/"
    response = client.post("/inspirations/import", data={"url": url}, follow_redirects=False)
    assert (
        response.headers["location"]
        == "/inspirations?source=https%3A%2F%2Fwww.instagram.com%2Fp%2FX%2F"
    )
    assert "2 looks from" in client.get(response.headers["location"]).text
    page = client.get(f"/inspirations/{ids[1]}").text
    assert 'class="active" aria-current="page"><img' in page and "All 2</a>" in page


def test_similar_owned_items_are_suggested(client, session, fake_ai):
    session.add(Item(name="Grey joggers", category=Category.BOTTOM, color="grey"))
    session.add(Item(name="Black jeans", category=Category.BOTTOM, color="black"))
    session.commit()
    page = client.get(f"/inspirations/{inspiration_id(upload(client))}").text
    assert "Grey joggers" in page and "Black jeans" not in page


def test_edit_and_delete(client, session, fake_ai):
    insp_id = inspiration_id(upload(client))
    insp = session.get(Inspiration, insp_id)
    piece_id = insp.pieces[1].id
    client.post(
        f"/inspirations/pieces/{piece_id}", data={"name": "Grey joggers", "category": "bottom"}
    )
    session.expire_all()
    assert session.get(InspirationPiece, piece_id).name == "Grey joggers"

    client.post(f"/inspirations/pieces/{piece_id}/delete")
    assert session.get(InspirationPiece, piece_id) is None

    photo = insp.photo
    client.post(f"/inspirations/{insp_id}/delete")
    session.expire_all()
    assert session.get(Inspiration, insp_id) is None
    assert session.exec(select(InspirationPiece)).first() is None
    assert not media_file(photo).exists()


def test_ai_wrapper_returns_parsed_output_and_handles_refusal():
    calls = []

    def parse(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=ANALYSIS)

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    wrapper = ai.AI(client, "claude-opus-5-5")
    assert wrapper.extract(LookAnalysis, "describe") is ANALYSIS
    assert calls[0]["fallbacks"] == "default"
    assert calls[0]["output_format"] is LookAnalysis

    client.beta.messages.parse = lambda **kw: SimpleNamespace(
        stop_reason="refusal", parsed_output=None
    )
    with pytest.raises(AIError):
        wrapper.extract(LookAnalysis, "describe")


def test_get_ai_respects_provider(monkeypatch):
    assert ai.get_ai() is None
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("WARDROBE_ANTHROPIC_API_KEY", "test-key")
    config.get_settings.cache_clear()
    assert isinstance(ai.get_ai(), ai.AI)


def test_missing_credentials_become_ai_error(monkeypatch):
    def parse(**kwargs):
        raise TypeError('"Could not resolve authentication method. Expected one of api_key"')

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    with pytest.raises(AIError, match="No Anthropic credentials"):
        ai.AI(client, "claude-opus-5-5").extract(LookAnalysis, "describe")


def test_shop_all_pending_looks(client, session, monkeypatch):
    from wardrobe.inspirations import add_inspiration

    ids = [add_inspiration(session, "inspirations/x.jpg", "post").id for _ in range(2)]
    assert "shop-all" not in client.get("/inspirations").text  # AI off
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(error=AIError("boom")))
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    config.get_settings.cache_clear()
    assert "2 looks with pieces not searched yet" in client.get("/inspirations").text
    client.post("/inspirations/shop-all", data={"source": "post"})
    session.expire_all()
    assert [session.get(Inspiration, i).status for i in ids] == ["failed", "failed"]


def test_auto_shop_off_only_skips_automatic_searches(client, session, fake_ai, monkeypatch):
    monkeypatch.setenv("WARDROBE_AUTO_SHOP", "false")
    config.get_settings.cache_clear()
    insp_id = inspiration_id(upload(client))
    assert len(fake_ai.searches) == 1  # breakdown only
    client.post(f"/inspirations/{insp_id}/shop")
    assert len(fake_ai.searches) == 1 + 2 * search_parts()  # explicit: every piece


def test_progress_polls_are_cheap_and_reload_on_change(client, session):
    from wardrobe.inspirations import add_inspiration
    from wardrobe.models import LookStatus

    working, done = (add_inspiration(session, "inspirations/x.jpg") for _ in range(2))
    working.status, working.status_detail = LookStatus.SHOPPING, "Searching shops: 1 of 3"
    done.status = LookStatus.DONE
    session.commit()

    # Look page: the banner while the stage is unchanged, a reload once it moves on.
    response = client.get(f"/inspirations/{working.id}/progress?seen=shopping")
    assert "Searching shops: 1 of 3" in response.text and "HX-Refresh" not in response.headers
    response = client.get(f"/inspirations/{working.id}/progress?seen=analysing")
    assert response.headers["HX-Refresh"] == "true"
    assert (
        f'hx-get="/inspirations/{working.id}/progress?seen=shopping"'
        in client.get(f"/inspirations/{working.id}").text
    )

    # List page: nothing while all are still working, a reload when one has finished.
    assert client.get(f"/inspirations/progress?id={working.id}").status_code == 204
    finished = client.get(f"/inspirations/progress?id={working.id}&id={done.id}")
    assert finished.headers["HX-Refresh"] == "true"
    assert f"/inspirations/progress?id={working.id}" in client.get("/inspirations").text


def test_foreign_prices_are_converted_roughly_for_sorting(session, ai_on):
    insp = Inspiration(photo="inspirations/x.jpg", pieces=[InspirationPiece(name="Cap")])
    session.add(insp)
    session.commit()
    piece = insp.pieces[0]
    for url, price, currency in [("a", 50.0, "PLN"), ("b", 5.0, "EUR"), ("c", None, "PLN"),
                                 ("d", 20.0, "PLN")]:  # fmt: skip
        session.add(Product(url=url, piece_id=piece.id, price=price, currency=currency))
    session.commit()
    session.expire_all()
    piece = session.get(InspirationPiece, piece.id)
    # 5 EUR ≈ 21.50 PLN sits between 20 and 50 PLN; the unpriced offer goes last.
    assert [p.url for p in piece.offers()] == ["d", "b", "a", "c"]
    euro = next(p for p in piece.offers() if p.url == "b")
    assert (euro.local_price, euro.converted) == (21.5, True)
    assert piece.cheapest.url == "d"


def test_known_delivery_is_added_and_unknown_is_flagged(client, session, ai_on):
    from wardrobe.look import look_total

    insp = Inspiration(photo="inspirations/x.jpg", pieces=[InspirationPiece(name="Cap")])
    session.add(insp)
    session.commit()
    piece = insp.pieces[0]
    session.add_all([
        Product(url="cheap", piece_id=piece.id, price=77.99, currency="PLN", match="exact",
                shipping_cost=21.99),
        Product(url="free", piece_id=piece.id, price=89.9, currency="PLN", match="exact",
                shipping_cost=0),
        Product(url="usd", piece_id=piece.id, price=20.0, currency="USD", match="exact"),
    ])  # fmt: skip
    session.commit()
    session.expire_all()
    piece = session.get(InspirationPiece, piece.id)
    # 77.99 + 21.99 delivery = 99.98 loses to 89.90 with free delivery; $20 ≈ 80 zł + shipment.
    assert [p.url for p in piece.offers()] == ["usd", "free", "cheap"]
    total = look_total(session.get(Inspiration, insp.id))
    assert (total.originals, total.approximate, total.plus_shipping) == (80.0, True, True)
    page = client.get(f"/inspirations/{insp.id}").text
    assert "≈ 80.00 PLN" in page and "+ delivery?" in page and "free delivery" in page
    assert "+ 21.99 PLN delivery" in page


def test_reanalysis_keeps_refound_products_and_drops_the_rest(client, session, fake_ai):
    insp_id = inspiration_id(upload(client))
    stale = Product(
        url="https://x.pl/stale", piece_id=session.get(Inspiration, insp_id).pieces[1].id
    )
    session.add(stale)
    session.commit()
    stale_id = stale.id
    kept_id = session.exec(select(Product.id).where(Product.url == "https://zalando.pl/cap")).one()
    client.post(f"/inspirations/{insp_id}/analyze")
    session.expire_all()
    assert session.get(Product, kept_id).piece_id is not None  # found again: history kept
    assert session.get(Product, stale_id) is None


def test_deleting_a_look_removes_its_products(client, session, fake_ai):
    insp_id = inspiration_id(upload(client))
    assert session.exec(select(Product)).all()
    client.post(f"/inspirations/{insp_id}/delete")
    assert session.exec(select(Product)).all() == []


def test_a_running_look_is_not_queued_twice(client, session, fake_ai):
    from wardrobe.models import LookStatus

    insp_id = inspiration_id(upload(client))
    insp = session.get(Inspiration, insp_id)
    insp.status = LookStatus.SHOPPING
    session.commit()
    calls = len(fake_ai.calls)
    client.post(f"/inspirations/{insp_id}/analyze")
    assert len(fake_ai.calls) == calls


def test_unfinished_looks_resume_on_startup(session, fake_ai):
    from wardrobe import look
    from wardrobe.inspirations import add_inspiration
    from wardrobe.models import LookStatus

    insp = add_inspiration(session, "inspirations/missing.jpg")  # photo file is gone
    insp.status = LookStatus.SHOPPING  # the server stopped mid-way
    session.commit()
    look.resume().join(timeout=10)
    session.expire_all()
    insp = session.get(Inspiration, insp.id)
    assert insp.status == LookStatus.FAILED  # tried again; an unexpected error ends the run
    assert insp.status_detail.startswith("Unexpected error")
    assert look.resume() is None  # nothing left unfinished


def test_unsearched_pieces_are_flagged(client, session):
    from wardrobe.inspirations import add_inspiration

    insp = add_inspiration(session, "inspirations/x.jpg")
    client.post(f"/inspirations/{insp.id}/pieces", data={"name": "Green knit", "category": "top"})
    page = client.get(f"/inspirations/{insp.id}").text
    assert "not searched yet" in page and "No shop has been checked for this piece yet" in page
    assert "1 not searched" in client.get("/inspirations").text
    piece = session.exec(select(InspirationPiece)).one()
    piece.sources_checked = "Zara"  # searched, nothing found
    session.commit()
    page = client.get(f"/inspirations/{insp.id}").text
    assert "not searched yet" not in page and "Original not identified" in page
