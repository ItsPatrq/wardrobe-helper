"""Buy list, filters, size reading, persistent jobs, usage-limit pauses and formatting."""

import os
import time
from datetime import timedelta

import pytest
from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import ai, config, jobs, look, pricing
from wardrobe.ai import LimitReached
from wardrobe.buying import best_offer, rank
from wardrobe.models import (
    BodyProfile,
    Category,
    Decision,
    Inspiration,
    InspirationPiece,
    Item,
    JobRecord,
    Match,
    PricePoint,
    Product,
    utcnow,
)
from wardrobe.sizes import fits
from wardrobe.web import format_money, price_chart


def add_look(session, *pieces, title="Look"):
    insp = Inspiration(photo="inspirations/x.jpg", title=title, pieces=list(pieces))
    session.add(insp)
    session.commit()
    return insp


def offer(piece, url, price, **extra):
    extra.setdefault("title", url)
    extra.setdefault("shop", url.split("/")[2])
    return Product(url=url, piece_id=piece.id, price=price, currency="PLN", **extra)


def tee(name="White tee"):
    return InspirationPiece(name=name, category=Category.TOP, sources_checked="Allegro")


# ---- Buy list ----


def test_best_offer_weighs_size_and_a_checked_price_over_a_small_saving(session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    unsure = offer(piece, "https://a.pl/1", 90.0)  # cheapest, but size and price unknown
    sure = offer(piece, "https://b.pl/2", 100.0, in_my_size=True, verified=True)
    wrong = offer(piece, "https://c.pl/3", 50.0, in_my_size=False)
    session.add_all([unsure, sure, wrong])
    session.commit()
    session.refresh(piece)
    assert rank(unsure) > rank(sure)
    assert best_offer(piece).url == "https://b.pl/2"
    assert rank(wrong) == float("inf")


def test_buy_list_shows_each_piece_once_and_records_decisions(client, session, ai_on):
    first = add_look(session, tee(), title="First").pieces[0]
    session.add(offer(first, "https://b.pl/2", 100.0, in_my_size=True, verified=True))
    session.commit()
    add_look(session, InspirationPiece(name="White tee", category=Category.TOP,
                                       same_as_id=first.id), title="Second")  # fmt: skip
    page = client.get("/buy").text
    assert page.count('id="buy-') == 1 and "in 2 looks" in page
    assert "100.00 PLN" in page

    client.post(f"/buy/pieces/{first.id}/decision", data={"to": "want"})
    session.refresh(first)
    assert first.decision == Decision.WANT
    assert 'id="buy-' not in client.get("/buy").text  # decided: not on "to decide" any more
    assert 'id="buy-' in client.get("/buy?show=want").text

    client.post(f"/buy/pieces/{first.id}/decision", data={"to": "bought"})
    session.expire_all()
    assert session.exec(select(Product)).one().tracked is False  # bought: no more checks
    assert 'id="buy-' not in client.get("/buy").text  # "to decide" hides bought pieces
    assert 'id="buy-' in client.get("/buy?show=bought").text

    client.post(f"/buy/pieces/{first.id}/decision", data={"to": "none"})  # undo
    session.expire_all()
    assert session.get(InspirationPiece, first.id).decision == Decision.NONE


def test_unfound_pieces_can_be_queued_for_a_deeper_search(client, session, ai_on, monkeypatch):
    found = add_look(session, tee()).pieces[0]
    session.add(offer(found, "https://b.pl/2", 100.0))
    missing = add_look(session, InspirationPiece(name="Lilac runners", category=Category.SHOES,
                                                 sources_checked="Allegro")).pieces[0]  # fmt: skip
    session.commit()
    page = client.get("/buy/unfound").text
    assert "Lilac runners" in page and "White tee" not in page

    queued = []

    def fake_queue(pieces, kind, mode):
        queued.append(([p.id for p in pieces], kind, mode))

    monkeypatch.setattr(look, "start_queue", fake_queue)
    form = {"piece_id": [missing.id], "mode": "thorough"}
    response = client.post("/buy/unfound/search", data=form, follow_redirects=False)
    assert response.headers["location"] == "/searches"
    assert queued == [([missing.id], "search", "thorough")]


def test_queue_searches_pieces_one_after_another(client, session, ai_on, monkeypatch):
    from wardrobe.shopping import ProductSearch

    pieces = add_look(
        session, tee(), InspirationPiece(name="Cap", category=Category.HEADWEAR)
    ).pieces
    fake = FakeAI(answer=ProductSearch(products=[], checked_sources=["Allegro"]))
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    look.start_queue(list(pieces), "search", "quick").join(timeout=20)
    session.expire_all()
    assert all(session.get(InspirationPiece, p.id).searched_with == "quick" for p in pieces)
    assert [j.stage for j in jobs.all_jobs()] == ["done", "done"]


# ---- Usage limit pauses ----


def test_limit_reset_time_is_read_from_the_error(monkeypatch):
    monkeypatch.setattr(look.limits, "latest", lambda: {})
    now = time.mktime((2026, 12, 6, 15, 5, 0, 0, 0, -1))
    at = look.limit_resets_at("You've hit your 5-hour limit · resets 5:40pm (Europe/Warsaw)", now)
    assert time.localtime(at)[3:5] == (17, 40)
    tomorrow = look.limit_resets_at("hit your limit · resets 11am", now)
    assert tomorrow - now > 12 * 3600  # 11am already passed today
    assert look.limit_resets_at("hit your limit", now) == now + 1800


def test_a_search_cut_off_by_the_limit_pauses_and_resumes(client, session, ai_on, monkeypatch):
    from wardrobe.shopping import ProductSearch

    piece = add_look(session, tee()).pieces[0]
    calls = []

    class Flaky(FakeAI):
        def extract(self, schema, *args, **kwargs):
            if schema is ProductSearch:
                calls.append(1)
                if len(calls) == 1:
                    raise LimitReached("Claude Code error: You've hit your 5-hour limit")
            return super().extract(schema, *args, **kwargs)

    empty = ProductSearch(products=[], checked_sources=["A"])
    monkeypatch.setattr(ai, "get_ai", lambda: Flaky(answer=empty))
    monkeypatch.setattr(look, "limit_resets_at", lambda message: time.time() - 120)
    stages = []
    monkeypatch.setattr(look, "_sleep", lambda s: stages.append(s))
    job = look.start_piece_search(piece, "search", "quick")
    look.search_piece(job.id, piece.id, "search", "quick")
    assert len(calls) > 2  # searched again after the pause
    assert jobs.get(job.id).stage == "done" and not jobs.get(job.id).error


def test_a_limit_too_far_away_fails_the_search(client, session, ai_on, monkeypatch):
    piece = add_look(session, tee()).pieces[0]
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(error=LimitReached("hit your weekly limit")))
    monkeypatch.setattr(look, "limit_resets_at", lambda message: time.time() + 3 * 86400)
    job = look.start_piece_search(piece, "search", "quick")
    look.search_piece(job.id, piece.id, "search", "quick")
    assert "weekly limit" in jobs.get(job.id).error


# ---- Jobs shared between processes ----


def test_jobs_of_other_processes_are_listed_and_can_be_cancelled(client, session):
    record = JobRecord(
        pid=os.getppid(),
        kind="search (thorough)",
        title="Lilac runners",
        href="/inspirations/1",
        stage="searching shops",
        started=time.time(),
    )
    session.add(record)
    session.commit()
    listed = [j for j in jobs.all_jobs() if j.id == record.id]
    assert listed and listed[0].external and listed[0].active
    assert "started outside the web app" in client.get("/searches").text
    assert jobs.cancel(record.id)
    session.refresh(record)
    assert record.cancel_requested


def test_jobs_of_dead_processes_end_as_interrupted(client, session, monkeypatch):
    session.add(JobRecord(pid=999_999, kind="look", title="Old", started=time.time()))
    session.commit()
    monkeypatch.setattr(jobs, "_alive", lambda pid: False)
    job = next(j for j in jobs.all_jobs() if j.title == "Old")
    assert job.stage == "interrupted" and not job.active


def test_usage_estimates_come_from_finished_jobs(client, session):
    for used in (10.0, 20.0, 30.0):
        session.add(JobRecord(kind="search (thorough)", stage="done", used_five_hour=used,
                              finished=time.time()))  # fmt: skip
    session.commit()
    assert jobs.estimate("search (thorough)") == 20.0
    assert jobs.estimate("search (quick)") is None


# ---- Shopping page ----


def test_shopping_filters_hide_turned_down_offers_and_page(client, session):
    piece = add_look(session, tee()).pieces[0]
    session.add_all([
        offer(piece, "https://a.pl/fit", 50.0, in_my_size=True, title="Fits"),
        offer(piece, "https://a.pl/unknown", 60.0, title="Unknown size"),
        offer(piece, "https://a.pl/no", 70.0, photo_rejection="different colour", tracked=False,
              title="Rejected"),
    ])  # fmt: skip
    session.commit()
    page = client.get("/shopping").text
    assert "Fits" in page and "Unknown size" in page and "Rejected" not in page
    page = client.get("/shopping?size=1").text
    assert "Fits" in page and "Unknown size" not in page
    assert "Rejected" in client.get("/shopping?rejected=1").text
    assert "Unknown size" in client.get("/shopping?q=unknown").text
    session.add_all([offer(piece, f"https://b.pl/{i}", 10.0 + i) for i in range(60)])
    session.commit()
    page = client.get("/shopping").text
    assert "page 1 of 2" in page and "Next →" in page


def test_shops_that_block_checks_are_grouped(client, session):
    piece = add_look(session, tee()).pieces[0]
    error = "Client error '403 Forbidden' for url 'https://cos.com/x'"
    session.add(offer(piece, "https://cos.com/x", 99.0, last_error=error))
    session.commit()
    page = client.get("/shopping").text
    assert "1 shop block automatic price checks" in page and "shop blocks checks" in page


def test_turned_down_offers_are_not_price_checked(session, client):
    piece = add_look(session, tee()).pieces[0]
    session.add_all([offer(piece, "https://a.pl/keep", 1.0),
                     offer(piece, "https://a.pl/no", 1.0, photo_rejection="no")])  # fmt: skip
    session.commit()
    assert [p.url for p in pricing.due_products(session, 12)] == ["https://a.pl/keep"]


def test_second_hand_listings_are_checked_more_often(session, client):
    piece = add_look(session, tee()).pieces[0]
    five_hours_ago = utcnow() - timedelta(hours=5)
    session.add_all([
        offer(piece, "https://shop.pl/new", 1.0, last_checked=five_hours_ago),
        offer(piece, "https://olx.pl/used", 1.0, last_checked=five_hours_ago,
              match=Match.SECOND_HAND),
    ])  # fmt: skip
    session.commit()
    assert [p.url for p in pricing.due_products(session, 12)] == ["https://olx.pl/used"]


# ---- Sizes in listing text ----


PROFILE = BodyProfile(size_general="S", size_general_alt="M", size_trousers="W34 L34",
                      size_shoes_eu="41")  # fmt: skip


@pytest.mark.parametrize(
    ("text", "category", "expected"),
    [
        ("Koszulka Nike rozm. M", Category.TOP, True),
        ("Bluza oversize rozmiar: XL", Category.TOP, False),
        ("T-shirt (L)", Category.TOP, False),
        ("Biała koszulka basic", Category.TOP, None),
        ("Levi's 527 bootcut (48 / W32)", Category.BOTTOM, False),
        ("Jeansy W35 L34", Category.BOTTOM, True),
        ("Spodnie 34/34", Category.BOTTOM, True),
        ("Nike Air Force 1 rozm. 41", Category.SHOES, True),
        ("Veja Campo rozmiar 42", Category.SHOES, False),
    ],
)
def test_sizes_named_in_listing_text(text, category, expected):
    assert fits(text, category, PROFILE) is expected


def test_listing_size_is_read_when_the_price_is_recorded(session, client):
    session.add(BodyProfile(id=1, size_general="M"))
    piece = add_look(session, tee()).pieces[0]
    product = offer(piece, "https://vinted.pl/1", 30.0, title="Koszulka rozm. M")
    session.add(product)
    session.commit()
    pricing.record_price(session, product, pricing.PriceInfo(30.0, "PLN"))
    assert product.in_my_size is True


# ---- Looks list, look page, nav ----


def test_looks_list_filters(client, session):
    add_look(session, title="Never analysed")
    piece = add_look(session, tee(), title="Nothing found").pieces[0]
    assert piece.searched
    page = client.get("/inspirations?show=missing").text
    assert "Nothing found" in page and "Never analysed" not in page
    page = client.get("/inspirations?show=unanalysed").text
    assert "Never analysed" in page and "Nothing found" not in page


def test_look_page_summary_and_empty_wardrobe(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add(offer(piece, "https://b.pl/2", 100.0, in_my_size=True))
    session.commit()
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "Best buy per piece" in page and 'data-filter="size"' not in page  # one offer
    assert "Recreate with my clothes" not in page  # nothing in the wardrobe to recreate with
    session.add(Item(name="Tee"))
    session.commit()
    assert "Recreate with my clothes" in client.get(f"/inspirations/{piece.inspiration_id}").text


def test_navigation_groups_and_onboarding(client):
    page = client.get("/").text
    assert "Start here" in page and "Set your sizes" in page and "Add a look you like" in page
    assert (
        ">Buy list</a>" in page
        and ">Outfits</a>" in page
        and "nav-more" in page
        and "add clothes first" in page
    )


def test_ai_off_banner_and_disabled_search_buttons(client, session):
    piece = add_look(session, tee()).pieces[0]
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "AI is not set up" in page and "disabled" in page


# ---- Formatting and charts ----


def test_money_is_formatted_for_polish(monkeypatch):
    assert format_money(1234.5, "PLN") == "1234.50 PLN"
    monkeypatch.setenv("WARDROBE_LANGUAGE", "pl")
    config.get_settings.cache_clear()
    assert format_money(1234.5, "PLN") == "1 234,50 zł"
    assert format_money(None, "PLN") == "—"


def test_inflated_discount_shows_the_30_day_low_instead_of_a_percentage(client, session):
    piece = add_look(session, tee()).pieces[0]
    session.add(offer(piece, "https://a.pl/x", 77.0, regular_price=119.0, lowest_30d=71.0))
    session.commit()
    page = client.get("/shopping?q=a.pl").text
    assert "30-day low 71.00 PLN" in page and "−35%" not in page


def test_price_chart_marks_the_30_day_low(session, client):
    piece = add_look(session, tee()).pieces[0]
    product = offer(piece, "https://a.pl/x", 80.0, lowest_30d=70.0)
    session.add(product)
    session.commit()
    start = utcnow() - timedelta(days=2)
    session.add_all([
        PricePoint(product_id=product.id, price=100.0, checked_at=start, verified=False),
        PricePoint(product_id=product.id, price=80.0, checked_at=start + timedelta(days=1),
                   verified=True),
    ])  # fmt: skip
    session.commit()
    session.refresh(product)
    chart = price_chart(product)
    assert chart["reference"]["price"] == 70.0 and chart["low"] == 70.0
    assert [p["verified"] for p in chart["points"]] == [False, True]
    assert "dashed: 30-day lowest" in client.get(f"/shopping/products/{product.id}").text


def test_old_price_history_is_backfilled_as_page_reads(session, client):
    from wardrobe import db

    piece = add_look(session, tee()).pieces[0]
    product = offer(piece, "https://a.pl/x", 80.0)
    session.add(product)
    session.commit()
    session.add_all([PricePoint(product_id=product.id, price=p) for p in (100.0, 90.0, 80.0)])
    session.commit()
    db.backfill(db.get_engine(), {"pricepoint.verified"})
    session.expire_all()
    points = session.exec(select(PricePoint).order_by(PricePoint.id)).all()
    assert [p.verified for p in points] == [False, True, True]  # the first came from a search


def test_blocked_shops_are_grouped_by_domain(session, client):
    from wardrobe.buying import blocked_shops

    piece = add_look(session, tee()).pieces[0]
    error = "Client error '403 Forbidden'"
    session.add_all([
        offer(piece, "https://www.levi.com/PL/a", 1.0, shop="Levi's", last_error=error),
        offer(piece, "https://levi.com/PL/b", 1.0, shop="Levi's PL", last_error=error),
        offer(piece, "https://www.levi.com/PL/c", 1.0, shop="Levi's", last_error=error),
    ])  # fmt: skip
    session.commit()
    assert blocked_shops(piece.products) == [("levi.com", "Levi's", 3)]
    assert "https://levi.com/PL/b" in client.get("/shopping?domain=levi.com").text


def test_size_is_not_asked_of_accessories(session, client, ai_on):
    look_ = add_look(session, InspirationPiece(name="Sunglasses", category=Category.ACCESSORY))
    product = offer(look_.pieces[0], "https://a.pl/x", 100.0, verified=True)
    session.add(product)
    session.commit()
    assert not product.size_matters and rank(product) == 100.0
    assert "size?" not in client.get(f"/inspirations/{look_.id}").text
