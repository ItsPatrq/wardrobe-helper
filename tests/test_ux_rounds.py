"""Design review rounds: decisions in place, undo, honest prices, finding looks again."""

import json
import time

from sqlmodel import select

from tests.test_ux import add_look, offer, tee
from wardrobe import db, jobs, limits, pricing
from wardrobe.models import (
    BodyProfile,
    Category,
    Decision,
    InspirationPiece,
    Item,
    PricePoint,
    Product,
)
from wardrobe.pricing import PriceInfo
from wardrobe.web import link_items, plan_usage

HTMX = {"HX-Request": "true"}


def event_of(response) -> dict:
    assert response.status_code == 204
    return next(iter(json.loads(response.headers["hx-trigger"]).values()))


# ---- Deciding ----


def test_a_decision_answers_htmx_with_what_changed_and_how_to_undo_it(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add_all([
        offer(piece, "https://a.pl/1", 90.0, in_my_size=True, verified=True),
        offer(piece, "https://a.pl/2", 95.0, tracked=False),  # not checked before either
    ])  # fmt: skip
    session.commit()
    url = f"/buy/pieces/{piece.id}/decision"
    on_buy = HTMX | {"HX-Current-URL": "http://x/buy"}
    done = event_of(client.post(url, data={"decision": "bought"}, headers=on_buy))
    assert done["value"] == "bought" and "White tee" in done["text"]
    assert done["link"]["href"].startswith("/wardrobe/new?product_id=")
    assert done["summary"]["counts"] == {"open": 0, "want": 0, "bought": 1, "skip": 0, "all": 1}

    event_of(client.post(done["undo"]["url"], data=done["undo"]["values"], headers=HTMX))
    session.expire_all()
    assert session.get(InspirationPiece, piece.id).decision == Decision.NONE
    tracked = {p.url: p.tracked for p in session.exec(select(Product))}
    assert tracked == {"https://a.pl/1": True, "https://a.pl/2": False}  # as before


def test_pieces_without_a_buyable_offer_are_not_found_rather_than_to_decide(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add(offer(piece, "https://a.pl/1", 90.0, in_my_size=False))
    session.commit()
    assert f'id="buy-{piece.id}"' not in client.get("/buy").text
    assert "1 offer, none in your size" in client.get("/buy/unfound").text


def test_turning_an_offer_down_on_the_buy_list_shows_the_next_best(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add_all([
        offer(piece, "https://a.pl/1", 50.0, title="Wrong tee"),
        offer(piece, "https://a.pl/2", 60.0, title="Right tee"),
    ])  # fmt: skip
    session.commit()
    wrong = session.exec(select(Product).where(Product.title == "Wrong tee")).one()
    down = event_of(client.post(f"/shopping/products/{wrong.id}/reject", headers=HTMX))
    assert down["piece"] == piece.id and down["undo"]["url"].endswith("/restore")
    row = client.get(f"/buy/pieces/{piece.id}/row").text
    assert "Right tee" in row and "Wrong tee" not in row
    assert "Right tee" in client.get(f"/inspirations/pieces/{piece.id}/summary").text


def test_adding_a_bought_offer_to_the_wardrobe_marks_the_piece_bought(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add(offer(piece, "https://a.pl/1", 50.0))
    session.commit()
    product = session.exec(select(Product)).one()
    form = {"name": "Tee", "product_id": product.id}
    client.post("/wardrobe", data=form)
    session.expire_all()
    assert session.get(InspirationPiece, piece.id).decision == Decision.BOUGHT
    assert "In your wardrobe" in client.get("/buy?show=bought").text


# ---- Honest prices ----


def test_a_price_of_zero_is_ignored(session, client):
    piece = add_look(session, tee()).pieces[0]
    product = offer(piece, "https://a.pl/1", 50.0)
    session.add(product)
    session.commit()
    pricing.record_price(session, product, PriceInfo(0.0, "PLN"), verified=True)
    assert product.price == 50.0 and not product.history


def test_another_currency_is_not_a_discount(session, client, ai_on):
    piece = add_look(session, tee()).pieces[0]
    product = offer(piece, "https://a.pl/1", None)
    session.add(product)
    session.commit()
    pricing.record_price(session, product, PriceInfo(40.54, "PLN"))
    pricing.record_price(session, product, PriceInfo(9.0, "EUR"), verified=True)
    session.commit()
    session.refresh(product)
    assert product.discount_percent == 0 and product.promo == ""
    assert [p.price for p in product.readings] == [9.0]
    page = client.get(f"/shopping/products/{product.id}").text
    assert "≈ 38.70 PLN" in page and "9.00 EUR" in page


def test_stored_misreadings_are_repaired_once(session, client):
    piece = add_look(session, tee()).pieces[0]
    mixed = offer(piece, "https://a.pl/1", 9.0, highest_price=40.54, lowest_price=9.0)
    mixed.currency = "EUR"
    zero = offer(piece, "https://a.pl/2", 0.0, verified=True)
    session.add_all([mixed, zero])
    session.commit()
    session.add_all([
        PricePoint(product_id=mixed.id, price=40.54, currency="PLN"),
        PricePoint(product_id=mixed.id, price=9.0, currency="EUR"),
        PricePoint(product_id=zero.id, price=70.0, currency="PLN"),
        PricePoint(product_id=zero.id, price=0.0, currency="PLN"),
    ])  # fmt: skip
    session.commit()
    db.backfill(db.get_engine(), {"product.paused_by_purchase"})
    session.expire_all()
    assert (mixed.highest_price, mixed.lowest_price) == (9.0, 9.0)
    assert zero.price == 70.0 and not zero.verified


# ---- Looks ----


def test_looks_are_found_by_piece_style_and_source(client, session):
    add_look(session, tee(), title="Office")
    add_look(session, InspirationPiece(name="Suede clogs", category=Category.SHOES), title="Cafe")
    page = client.get("/inspirations?q=suede+shoes").text
    assert "Cafe" in page and "Office" not in page
    assert "No look matches “ballgown”" in client.get("/inspirations?q=ballgown").text


def test_a_failed_import_keeps_the_link(client, session, monkeypatch):
    from wardrobe.routers import inspirations
    from wardrobe.url_import import URLImportError

    def fail(*args):
        raise URLImportError("no photo found")

    monkeypatch.setattr(inspirations, "import_from_url", fail)
    page = client.post("/inspirations/import", data={"url": "https://x.pl/post?a=1"}).text
    assert "no photo found" in page and 'value="https://x.pl/post?a=1"' in page


# ---- Searches, limits, small things ----


def test_a_cancelled_search_says_so_at_once(client, session):
    job = jobs.start("search (quick)", "Tee", "/inspirations/1")
    bar = client.post(f"/searches/{job.id}/cancel", headers=HTMX).text
    assert "cancelling…" in bar and "<button" not in bar
    jobs.finish(job)


def test_usage_of_a_window_that_was_reset_is_not_shown(client):
    past, later = time.time() - 60, time.time() + 7200
    limits._latest.update(
        five_hour=0.63, five_hour_resets=past, seven_day=0.5, seven_day_resets=later
    )
    five, week = plan_usage()
    assert (five["percent"], five["over"]) == (0, True)
    assert (week["percent"], week["over"]) == (50, False)


def test_apostrophes_in_chat_are_not_item_links():
    assert "/wardrobe/" not in link_items("friend's wedding")
    assert '<a href="/wardrobe/12">#12</a>' in link_items("wear #12")


def test_listing_title_does_not_repeat_the_brand(client, session):
    session.add(BodyProfile(id=1))
    session.add(Item(name="Levi's 501 jeans", brand="Levi's"))
    session.commit()
    item = session.exec(select(Item)).one()
    assert "Levi&#39;s Levi&#39;s" not in client.get(f"/selling/items/{item.id}/listing").text
