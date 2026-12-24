"""Design review rounds: decisions in place, undo, honest prices, finding looks again."""

import io
import json
import time
from datetime import date, timedelta

from sqlmodel import select

from tests.test_ux import add_look, offer, tee
from wardrobe import db, jobs, limits, pricing
from wardrobe.ai import AIError
from wardrobe.bought import prefilled_item
from wardrobe.buying import best_offer, buy_rows, grouped, summary
from wardrobe.matching import likely_same, similar_items
from wardrobe.models import (
    OWNER_GONE,
    BodyProfile,
    Category,
    Decision,
    Inspiration,
    InspirationPiece,
    Item,
    Listing,
    ListingStatus,
    LookStatus,
    Match,
    Outfit,
    PricePoint,
    Product,
    utcnow,
)
from wardrobe.outfits import current_season, styles, suggest
from wardrobe.pricing import PriceInfo
from wardrobe.selling import draft_listing, listing_title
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
    done = event_of(client.post(url, data={"to": "bought"}, headers=on_buy))
    assert done["value"] == "bought" and "White tee" in done["text"]
    assert done["link"]["href"].startswith("/wardrobe/new?product_id=")
    assert done["summary"]["counts"] == {"open": 0, "want": 0, "bought": 1, "skip": 0}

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
    assert "Right tee" in client.get(f"/inspirations/{piece.inspiration_id}").text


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


def test_apostrophes_in_chat_are_not_item_links(client):
    assert "/wardrobe/" not in link_items("friend's wedding")
    assert '<a href="/wardrobe/12">#12</a>' in link_items("wear #12")


def test_listing_title_does_not_repeat_the_brand(client, session):
    session.add(BodyProfile(id=1))
    session.add(Item(name="Levi's 501 jeans", brand="Levi's"))
    session.commit()
    item = session.exec(select(Item)).one()
    assert "Levi&#39;s Levi&#39;s" not in client.get(f"/selling/items/{item.id}/listing").text


# ---- Round 2 ----


def test_sending_a_decision_twice_does_not_reverse_it(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add(offer(piece, "https://a.pl/1", 50.0))
    session.commit()
    for _ in range(2):
        event_of(client.post(f"/buy/pieces/{piece.id}/decision", data={"to": "skip"}, headers=HTMX))
    session.expire_all()
    assert session.get(InspirationPiece, piece.id).decision == Decision.SKIP
    page = client.get("/buy?show=skip")
    assert 'name="to" value="none"' in page.text  # pressing the chosen one takes it back
    assert page.headers["cache-control"] == "no-store"  # Back never shows old decisions


def add_pieces(session, count: int) -> list[InspirationPiece]:
    pieces = add_look(session, *(tee(name=f"Tee {n}") for n in range(count))).pieces
    session.add_all(offer(p, f"https://a.pl/{p.id}", 10.0 + p.id) for p in pieces)
    session.commit()
    return pieces


def test_buy_list_pages_survive_decisions_made_in_between(client, session, ai_on):
    pieces = add_pieces(session, 33)
    first = client.get("/buy").text
    assert first.count('class="buy-row"') == 30
    last = pieces[29].id
    client.post(f"/buy/pieces/{last}/decision", data={"to": "skip"})
    rest = client.get(f"/buy?after={last}", headers=HTMX).text
    assert rest.count('class="buy-row"') == 3 and "<html" not in rest


def test_decide_mode_queue_filters_and_batch(client, session, ai_on):
    pieces = add_pieces(session, 3)
    sure = session.exec(select(Product).where(Product.piece_id == pieces[2].id)).one()
    sure.in_my_size = sure.verified = True
    session.commit()
    page = client.get("/buy/decide").text
    assert f'data-queue="[{pieces[2].id}, {pieces[0].id}, {pieces[1].id}]"' in page
    assert f'data-queue="[{pieces[2].id}]"' in client.get("/buy/decide?size=1").text
    cheap = client.get(f"/buy/decide?max={10 + pieces[0].id}").text
    assert f'data-queue="[{pieces[0].id}]"' in cheap
    assert "Nothing left with this filter" in client.get("/buy/decide?category=shoes").text
    ids = [p.id for p in pieces]
    client.post("/buy/decisions", data={"piece_id": ids, "to": "skip"})
    assert "Everything is decided" in client.get("/buy/decide").text
    client.post("/buy/decisions", data={"piece_id": ids, "to": "none"})
    assert "1 of 3" in client.get("/buy/decide").text


def test_the_owner_can_pick_another_offer_than_the_best_ranked(client, session, ai_on):
    piece = add_look(session, tee()).pieces[0]
    session.add_all([offer(piece, "https://a.pl/1", 50.0, title="Cheap tee"),
                     offer(piece, "https://a.pl/2", 90.0, title="Nicer tee")])  # fmt: skip
    session.commit()
    ids = {p.title: p.id for p in session.exec(select(Product))}
    client.post(f"/buy/pieces/{piece.id}/choose", data={"product_id": ids["Nicer tee"]})
    row = client.get(f"/buy/pieces/{piece.id}/row").text
    assert "Nicer tee" in row and "your pick" in row
    assert "Buy this one instead" in client.get(f"/shopping/products/{ids['Cheap tee']}").text
    client.post(f"/buy/pieces/{piece.id}/choose", data={"product_id": ids["Cheap tee"]})
    session.expire_all()
    assert session.get(InspirationPiece, piece.id).chosen_id is None  # back to the ranking


def test_offer_photos_are_kept_and_removed_with_the_offer(client, session, monkeypatch):
    import httpx
    from PIL import Image

    from wardrobe import offer_photos, pricing
    from wardrobe.storage import media_file

    picture = io.BytesIO()
    Image.new("RGB", (900, 1200), "red").save(picture, "PNG")
    replies = {"/ok.png": httpx.Response(200, content=picture.getvalue(),
                                         headers={"content-type": "image/png"})}  # fmt: skip
    shop = httpx.MockTransport(lambda r: replies.get(r.url.path, httpx.Response(404)))
    monkeypatch.setattr(pricing, "http_client", lambda *a: httpx.Client(transport=shop))
    good = Product(url="https://a.pl/1", image_url="https://a.pl/ok.png")
    gone = Product(url="https://a.pl/2", image_url="https://a.pl/gone.png")
    session.add_all([good, gone])
    session.commit()
    assert offer_photos.keep(session, [good, gone]) == 1
    copy = media_file(good.photo)
    assert copy.exists() and max(Image.open(copy).size) <= 480 and gone.photo is None
    session.delete(good)
    session.commit()
    assert not copy.exists()


def test_price_verdict_says_it_in_one_sentence(session, ai_on):
    from wardrobe.web import price_verdict

    def product(*prices, **fields):
        points = [PricePoint(price=p, currency="PLN", verified=True) for p in prices]
        return Product(url="u", price=prices[-1], currency="PLN", history=points, **fields)

    assert price_verdict(product(50.0)) == ("unknown", "Can't tell yet: checked once.")
    assert "Same price since" in price_verdict(product(50.0, 50.0))[1]
    kind, text = price_verdict(product(80.0, regular_price=120.0, lowest_30d=100.0))
    assert kind == "real" and "(20%) below the 30-day lowest" in text
    assert price_verdict(product(80.0, regular_price=120.0, lowest_30d=70.0))[0] == "inflated"


def test_home_says_what_to_do_next(client, session, ai_on):
    pieces = add_pieces(session, 2)
    client.post(f"/buy/pieces/{pieces[0].id}/decision", data={"to": "want"})
    page = client.get("/").text
    assert "1 piece to decide" in page and "1 wanted" in page and "Add a few things you own" in page


def test_a_small_piece_is_cut_out_with_its_surroundings():
    from wardrobe.inspirations import crop_span

    assert crop_span(0.5, 0.52, 1000) == (410, 610)  # a ring: 20 px grows to 200
    assert crop_span(0.0, 0.01, 1000)[0] == 0 and crop_span(0.2, 0.8, 1000) == (152, 848)


# ---- Round 3 ----


def test_wearing_counts_once_a_day_and_can_be_taken_back(client, session):
    earlier = date.today() - timedelta(days=9)
    tee_, shoes = Item(name="Tee", times_worn=3, last_worn=earlier), Item(name="Shoes")
    outfit = Outfit(items=[tee_, shoes])
    session.add(outfit)
    session.commit()
    ids = outfit.id, tee_.id
    for _ in range(2):
        client.post(f"/wardrobe/{ids[1]}/worn")
        client.post(f"/outfits/{ids[0]}/worn")
    session.expire_all()
    assert (tee_.times_worn, shoes.times_worn, outfit.times_worn) == (4, 1, 1)
    assert "Worn today" in client.get(f"/wardrobe/{ids[1]}").text
    # The tee was worn on its own first: only its own undo takes that back.
    client.post(f"/outfits/{ids[0]}/worn", data={"undo": "1"})
    session.expire_all()
    assert (tee_.times_worn, shoes.times_worn, shoes.last_worn) == (4, 0, None)
    client.post(f"/wardrobe/{ids[1]}/worn", data={"undo": "1"})
    session.expire_all()
    assert (tee_.times_worn, tee_.last_worn) == (3, earlier)
    outfit.wear(earlier - timedelta(days=1))  # a lookbook photo from before
    assert (tee_.times_worn, tee_.last_worn) == (4, earlier)


def test_wearing_an_idea_saves_it_once(client, session):
    session.add_all([Item(name="Tee", category="top"), Item(name="Jeans", category="bottom")])
    session.commit()
    for _ in range(2):
        client.post("/outfits", data={"item_id": [1, 2], "wear": "1"})
    assert [o.times_worn for o in session.exec(select(Outfit))] == [1]


def test_ideas_vary_and_leave_out_what_was_just_worn():
    def item(n, category, **fields):
        return Item(id=n, name=str(n), category=category, color="grey", **fields)

    worn = item(4, Category.BOTTOM, last_worn=date.today())
    items = [item(n, Category.TOP) for n in (1, 2)] + [item(3, Category.BOTTOM), worn]
    items += [item(n, Category.SHOES) for n in (5, 6)]
    ideas = suggest(items, limit=2)
    assert len({s.items[2].id for s in ideas}) == 2 and ideas[0].items[1].id == 3
    first, others = suggest(items, limit=3), suggest(items, limit=3, skip=3)
    seen = [tuple(i.id for i in s.items) for s in first + others]
    assert len(set(seen)) == 6
    assert current_season(date(2026, 12, 24)) == "autumn-winter"


def test_a_wrong_measurement_is_shown_back_and_the_rest_saved(client, session):
    page = client.post("/profile", data={"chest_cm": "98 cm", "waist_cm": "around 80"}).text
    assert "Saved, except Waist" in page and 'value="around 80"' in page
    assert session.get(BodyProfile, 1).chest_cm == 98


def test_a_file_that_is_no_photo_keeps_the_form(client):
    files = {"photo": ("x.png", b"text", "image/png")}
    page = client.post("/wardrobe", data={"name": "Linen shirt"}, files=files).text
    assert "That file is not a photo" in page and 'value="Linen shirt"' in page


def test_wardrobe_search_matches_every_word_anywhere(client, session):
    session.add_all([
        Item(name="Wide-leg trousers", color="brown", category="bottom"),
        Item(name="Brown belt", category="accessory"),
    ])  # fmt: skip
    session.commit()
    page = client.get("/wardrobe?q=trouser brown").text
    assert "Wide-leg trousers" in page and "Brown belt" not in page
    assert "No match for" in client.get("/wardrobe?q=zzz").text


def test_deleting_an_item_says_which_outfits_lose_it(client, session):
    item = Item(name="Shoes")
    session.add(Outfit(items=[item]))
    session.commit()
    assert "It is in 1 outfit, which will lose it." in client.get(f"/wardrobe/{item.id}").text


def test_the_buy_list_reopens_through_the_piece_one_left_from(client, session, ai_on):
    pieces = add_pieces(session, 50)
    page = client.get(f"/buy?upto={pieces[34].id}").text
    assert page.count('class="buy-row"') == 45  # and ten more, to scroll it into place


# ---- Round 4 ----


def test_saving_a_listing_never_changes_its_status(client, session):
    item = Item(name="Tee")
    session.add(Listing(item=item, title="Tee", price=30, status=ListingStatus.POSTED))
    session.commit()
    page = client.get("/selling/listings/1").text
    form = page[page.index('id="listing"') :]
    first = form[form.index("<button") : form.index("</button>")]
    assert "status" not in first and "formaction" not in first  # what Enter presses
    client.post("/selling/listings/1", data={"title": "Tee", "price": "25"})
    session.expire_all()
    listing = session.get(Listing, 1)
    assert (listing.status, listing.price) == (ListingStatus.POSTED, 25)
    sold = client.post("/selling/listings/1", data={"title": "Tee", "price": 25, "status": "sold"})
    assert "Marked as sold for 25" in sold.text
    client.post("/selling/listings/1/status", data={"to": "posted"})
    session.expire_all()
    assert (listing.title, listing.status, item.status) == ("Tee", "posted", "listed")


def test_wanted_pieces_are_a_shopping_list_by_shop(client, session, ai_on):
    pieces = add_pieces(session, 3)
    for piece, shop in zip(pieces, ("Vinted (seller a)", "OLX", "Vinted (seller b)"), strict=True):
        piece.decision = Decision.WANT
        piece.products[0].shop, piece.products[0].match = shop, Match.SECOND_HAND
        piece.products[0].in_my_size = piece.products[0].verified = True
        piece.products[0].last_checked = utcnow()
    pieces[0].products[0].last_checked = utcnow() - timedelta(days=11)
    session.commit()
    rows = buy_rows(session)
    assert [(shop, len(rows)) for shop, rows in grouped(rows, "shop")] == [
        ("Vinted", 2),
        ("OLX", 1),
    ]
    assert sorted(row.ready for row in rows) == [False, True, True]  # 11 days: may be gone
    page = client.get("/buy?show=want").text
    assert page.count('class="buy-row shop-row"') == 3 and ">Gone</button>" in page


def test_a_gone_offer_makes_way_for_the_next_best(client, session, ai_on):
    piece = add_pieces(session, 1)[0]
    session.add(offer(piece, "https://b.pl/1", 90.0))
    session.commit()
    first = best_offer(piece)
    answer = client.post(f"/shopping/products/{first.id}/reject", data={"gone": 1}, headers=HTMX)
    detail = json.loads(answer.headers["hx-trigger"])["rejected"]
    assert detail["text"].startswith("Offer gone. Next best: 90.00")
    session.expire_all()
    assert first.photo_rejection == OWNER_GONE and best_offer(piece).url == "https://b.pl/1"


def test_adding_clothes_one_after_another(client, session):
    session.add(BodyProfile(id=1, size_general="S", size_shoes_eu="41"))
    session.commit()
    page = client.get("/wardrobe/new").text
    assert "checked" not in page and "&#34;shoes&#34;: &#34;41&#34;" in page
    data = {"name": "Merino crew", "category": "top", "another": "1"}
    page = client.post("/wardrobe", data=data).text
    assert "Added Merino crew" in page and "Save and add another" in page


def test_a_bought_piece_is_named_as_the_look_names_it():
    piece = InspirationPiece(
        name="Brown trousers", category="bottom", brand_guess="Dickies / Carhartt",
        material="cotton twill (possibly cotton-nylon)",
    )  # fmt: skip
    product = Product(title="Vintage W32 Y2K Pants (used)", shop="Vinted", url="https://v.pl/1")
    item = prefilled_item(piece, product, BodyProfile(size_general="S"))
    assert (item.name, item.material, item.brand, item.size) == (
        "Brown trousers", "cotton twill", "Dickies", "S",
    )  # fmt: skip
    assert (
        "Vintage W32" in item.notes
        and "Vintage" not in draft_listing(item, "OLX", None).description
    )


def test_listing_titles_are_cut_between_words_and_keep_the_size():
    shoes = Item(
        name="Metallic silver Y2K retro running sneakers with mesh", size="41",
        brand="ASICS Gel-1130 / Nike",
    )  # fmt: skip
    assert listing_title(shoes) == "ASICS Gel-1130 Metallic silver Y2K retro running sneakers 41"
    cap = Item(name="New Era 9FORTY cap", brand="New Era (MLB)")
    assert listing_title(cap) == "New Era 9FORTY cap"


def test_style_is_asked_only_when_there_is_a_choice():
    kinds = (Category.TOP, Category.BOTTOM, Category.SHOES)
    casual = [Item(id=n, name="x", category=c) for n, c in enumerate(kinds)]
    assert styles(casual, None) == []
    smart = [Item(id=9, name="x", category=Category.TOP, formality="smart-casual")]
    assert styles(casual + smart, None) == ["casual", "smart-casual"]


def test_outfits_are_named_after_their_main_pieces(client, session):
    outfit = Outfit(items=[
        Item(name="Brown wide-leg cargo trousers", category="bottom"),
        Item(name="Tommy Hilfiger quarter-zip sweatshirt, charcoal", category="top"),
        Item(name="Black leather jacket with collar", category="outerwear"),
    ])  # fmt: skip
    assert outfit.title == "Quarter-zip sweatshirt + cargo trousers"
    session.add(outfit)
    outfit.wear()
    session.commit()
    for page in ("/", "/outfits/suggest"):
        assert "Wearing today" in client.get(page).text


def test_implausible_measurements_are_not_saved(client, session):
    page = client.post("/profile", data={"chest_cm": "9999", "foot_length_cm": "28"}).text
    assert "Saved, except Chest" in page
    profile = session.get(BodyProfile, 1)
    assert (profile.chest_cm, profile.foot_length_cm) == (None, 28)


# ---- Round 5 ----


def test_an_empty_app_says_what_to_do_first(client, session, ai_on):
    page = client.get("/").text
    assert (
        "Start here" in page
        and "Set sizes" in page
        and page.count('action="/inspirations/import"') == 1
    )
    for url in ("/buy", "/buy?show=want", "/buy/decide"):
        page = client.get(url).text
        assert "No pieces yet." in page and "Everything is decided" not in page
    assert "Nothing is missing." in client.get("/buy/unfound").text
    assert "Add clothes first" in client.get("/selling").text
    look = add_look(session)
    look.status = LookStatus.SHOPPING
    session.commit()
    assert "Your look is being searched" in client.get("/buy").text
    assert "Your size is not set" in client.get(f"/inspirations/{look.id}").text
    client.post("/profile", data={"size_general": "S"})
    assert "Your size is not set" not in client.get(f"/inspirations/{look.id}").text
    assert "What next?" in client.get("/").text


def test_a_look_has_one_decision_per_piece_and_old_piece_links_open_it(client, session, ai_on):
    pieces = add_pieces(session, 3)
    look = pieces[0].inspiration_id
    page = client.get(f"/inspirations/{look}").text
    assert page.count('class="decisions"') == 3 and page.count('<details class="piece"') == 3
    old = client.get(f"/shopping/pieces/{pieces[1].id}", follow_redirects=False)
    assert old.headers["location"] == f"/inspirations/{look}#piece-{pieces[1].id}"
    data = {
        "url": "https://a.pl/1",
        "piece_id": pieces[0].id,
        "back": f"/inspirations/{look}#piece-1",
    }
    again = client.post("/shopping/products", data=data, follow_redirects=False)
    assert again.headers["location"].endswith("follow+that+offer#piece-1")


def test_real_deals_can_be_decided_on(client, session, ai_on):
    pieces = add_pieces(session, 3)
    deal = pieces[1].products[0]
    deal.lowest_30d, deal.regular_price, deal.in_my_size = deal.price * 2, deal.price * 2, True
    session.commit()
    page = client.get("/buy?deal=1").text
    assert page.count('class="buy-row"') == 1 and 'href="/buy/decide?deal=1"' in page
    assert f'data-queue="[{pieces[1].id}]"' in client.get("/buy/decide?deal=1").text
    assert "/buy?deal=1" in client.get("/").text


def test_shops_with_one_piece_share_a_heading(session, ai_on):
    pieces = add_pieces(session, 5)
    for piece, shop in zip(pieces, ("Ceneo", "ceneo.pl", "OLX", "Zara", "8a.pl"), strict=True):
        piece.products[0].shop = shop
    session.commit()
    groups = grouped(buy_rows(session), "shop")
    assert [(shop, len(rows)) for shop, rows in groups] == [("Ceneo", 2), ("Other shops", 3)]


def test_the_outfit_worn_today_is_no_idea_any_more(client, session):
    kinds = (Category.TOP, Category.BOTTOM, Category.SHOES)
    session.add_all(Item(name=f"My {c.value}", category=c) for c in kinds)
    session.commit()
    client.post("/outfits", data={"item_id": [1, 2, 3], "wear": "1"})
    page = client.get("/outfits/suggest").text
    assert "That is your only complete outfit" in page and "Wear this today" not in page


# ---- Round 6 ----


def test_a_filter_never_changes_what_the_wanted_pieces_cost(client, session, ai_on):
    pieces = add_pieces(session, 3)
    deal = pieces[0].products[0]
    deal.lowest_30d, deal.regular_price, deal.in_my_size = deal.price * 2, deal.price * 2, True
    session.commit()
    for piece in pieces[1:]:
        client.post(f"/buy/pieces/{piece.id}/decision", data={"to": "want"})
    session.expire_all()
    rows = buy_rows(session)
    plain = summary(rows)
    for size, only_deals in ((True, False), (False, True), (True, True)):
        now = summary(rows, size, only_deals)
        assert now["want"] == plain["want"] == 2 and now["want_check"] == plain["want_check"] >= 0
    page = client.get("/buy?show=want&deal=1").text
    assert "<span data-want-count>2</span> wanted" in page
    assert "No real deal among the pieces you want." in page and "See 1 to decide" in page


def test_a_failed_look_is_called_failed_and_can_be_tried_again(client, session, ai_on, monkeypatch):
    class Broken:
        def __getattr__(self, name):
            def fail(*args, **kwargs):
                raise AIError("overloaded")

            return fail

    monkeypatch.setattr("wardrobe.ai.get_ai", lambda: Broken())
    look = Inspiration(photo="x.jpg")
    session.add(look)
    session.commit()
    client.post(f"/inspirations/{look.id}/analyze")
    job = jobs.all_jobs()[0]
    assert (job.stage, job.title) == (
        "failed",
        f"Your new look · {look.created_at:%H:%M}",
    ) and job.error
    page = client.get("/searches").text
    assert f'action="/inspirations/{look.id}/shop"' in page and "Try again" in page
    assert "Search failed" in client.get("/").text
    newer = jobs.start("look", "Your new look", job.href, inspiration_id=look.id)
    jobs.finish(newer)
    assert "Try again" not in client.get("/searches").text


def test_a_failed_piece_search_is_repeated_as_it_was(client, session, ai_on):
    piece = add_pieces(session, 1)[0]
    look = piece.inspiration_id
    job = jobs.start("lookalikes (thorough)", "Tee", "/", inspiration_id=look, piece_id=piece.id)
    jobs.finish(job, "limit")
    page = client.get("/searches").text
    assert f'action="/shopping/pieces/{piece.id}/lookalikes"' in page
    assert 'name="mode" value="thorough"' in page


def test_a_look_row_says_how_certain_its_offer_is(client, session, ai_on):
    piece = add_pieces(session, 1)[0]
    offer = piece.products[0]
    offer.shop, offer.verified = "Kaufland.pl (Seller)", False
    session.commit()
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "Kaufland ↗" in page and "price not confirmed" in page and "+ delivery?" in page
    assert "for the one piece" in page and "1 piece<" in client.get("/inspirations").text


def test_first_steps_lead_back_to_the_list(client, session):
    def post(url, **data):
        return client.post(url, data=data, follow_redirects=False).headers["location"]

    assert post("/profile", size_general="S") == "/?done=sizes"
    assert "Sizes saved" in client.get("/?done=sizes").text
    for kind in ("top", "bottom", "shoes"):
        assert post("/wardrobe", name=f"My {kind}", category=kind) == "/?done=item"
    assert "Your first outfit is ready" in client.get("/?done=item").text
    assert post("/wardrobe", name="A fourth", category="top").startswith("/wardrobe/")
    assert '<details class="add-options" open>' in client.get("/inspirations?upload=1").text


def test_home_warns_about_second_hand_finds_that_may_be_gone(client, session, ai_on):
    piece = add_pieces(session, 1)[0]
    offer = piece.products[0]
    offer.match, offer.last_checked = Match.SECOND_HAND, utcnow() - timedelta(days=9)
    session.commit()
    client.post(f"/buy/pieces/{piece.id}/decision", data={"to": "want"})
    assert "1 second-hand find may be gone: check it first" in client.get("/").text


# ---- Round 7 ----


def test_all_offers_can_be_searched_with_every_field_at_its_default(client, session, ai_on):
    add_pieces(session, 2)
    form = {"q": "", "promo": "", "category": "", "look": "", "shop": "", "sort": "newest"}
    page = client.get("/shopping", params=form)
    assert page.status_code == 200 and "2 offers" in page.text


def test_a_wrong_address_gets_a_page_and_scripts_get_json(client):
    page = client.get("/inspirations/abc", headers={"accept": "text/html"})
    assert page.status_code == 422 and "That did not work" in page.text
    assert client.get("/inspirations/abc").json()["detail"]
    gone = client.get("/wardrobe/999", headers={"accept": "text/html"})
    assert gone.status_code == 404 and "It was deleted" in gone.text


def test_i_have_this_ends_the_search_for_a_piece(client, session, ai_on):
    piece = add_pieces(session, 1)[0]
    item = Item(name="Old tee", category=piece.category, color=piece.color or "white")
    session.add(item)
    session.commit()
    url = f"/inspirations/pieces/{piece.id}/owned"
    done = event_of(client.post(url, data={"item_id": item.id}, headers=HTMX))
    session.expire_all()
    assert piece.yours.name == "Old tee" and piece.decision == Decision.BOUGHT
    look = f"/inspirations/{piece.inspiration_id}"
    page = client.get(look).text
    assert "You have it" in page
    assert "Buy one after all" in page and 'class="chip decision want' not in page
    assert "In your wardrobe ✓" in client.get("/buy?show=bought").text
    client.post(f"/outfits/from-inspiration/{piece.inspiration_id}")
    assert session.exec(select(Outfit)).one().items == [item]

    client.post(done["undo"]["url"], data=done["undo"]["values"], headers=HTMX)
    session.expire_all()
    assert piece.yours is None and piece.decision == Decision.NONE
    client.post(url, data={"item_id": item.id})
    client.post(f"/wardrobe/{item.id}/delete")
    session.expire_all()
    assert piece.owned_item_id is None and client.get(look).status_code == 200


def test_a_belt_is_no_match_for_sunglasses_of_its_colour(session):
    glasses = InspirationPiece(name="Brown tortoiseshell sunglasses", category="accessory",
                               color="brown", inspiration_id=1)  # fmt: skip
    belt = Item(name="Brown leather belt", category="accessory", color="brown", material="leather")
    session.add(belt)
    session.commit()
    assert similar_items(session, [glasses]) == [[]] and not likely_same(glasses, belt)
    glasses.name = "Wide brown belts, two"
    assert similar_items(session, [glasses]) == [[belt]] and likely_same(glasses, belt)


def test_a_listing_needs_a_price_and_records_what_was_paid(client, session):
    item = Item(name="Tee")
    session.add(item)
    session.commit()
    client.post(f"/selling/items/{item.id}/listing", data={"title": "Tee", "price": ""})
    listing = session.exec(select(Listing)).one()
    url = f"/selling/listings/{listing.id}"
    assert "no price yet" in client.get("/selling").text
    page = client.post(url, data={"title": "My tee", "price": "", "status": "posted"}).text
    session.refresh(listing)
    assert "Set a price first" in page and listing.status == ListingStatus.DRAFT
    assert listing.title == "My tee"
    client.post(url, data={"title": "My tee", "price": "80", "status": "posted"})
    page = client.post(f"{url}/status", data={"to": "sold", "sold_price": "65,50"}).text
    assert "Marked as sold for 65.50" in page
    client.post(f"{url}/status", data={"to": "posted"})
    session.refresh(listing)
    assert (listing.price, listing.sold_price) == (80, None)


def test_selling_offers_something_to_pick_when_nothing_is_idle(client, session):
    session.add_all([Item(name="Worn tee", times_worn=3), Item(name="New tee")])
    session.commit()
    page = client.get("/selling").text
    assert "Pick something to sell" in page and page.index("New tee") < page.index("Worn tee")


def test_only_the_same_garment_is_asked_about():
    def same(name, colour, own, own_colour):
        piece = InspirationPiece(name=name, color=colour, inspiration_id=1)
        return likely_same(piece, Item(name=own, color=own_colour))

    assert same("Black baseball cap", "black", "Faded cap with logo", "washed black")
    assert same("Slim leather belt", "brown", "Brown leather belt", "dark brown, silver buckle")
    assert not same("Belt with silver buckle", "black, silver", "Belt", "dark brown, silver")
    assert not same("Light-wash jeans", "light blue", "Indigo jeans", "dark blue")
    assert not same("Blue shirt", "light blue", "Plaid flannel shirt", "slate blue, rust")
    assert not same("Light straight-leg sweatpants", "light grey", "Straight-leg jeans", "light")
    assert not same("Navy cap", "navy", "Black cap", "black")


def test_a_jacket_is_like_mine_only_when_made_of_the_same():
    def same(name, own):
        piece = InspirationPiece(name=name, color="black", category="outerwear", inspiration_id=1)
        return likely_same(piece, Item(name=own, color="black", category="outerwear"))

    assert not same("Black puffer jacket", "Cropped leather jacket")
    assert same("Black leather jacket", "Cropped leather jacket")
    assert same("Black zip jacket", "Cropped leather jacket")


def test_decide_mode_says_what_one_owns_already(client, session):
    piece = add_pieces(session, 1)[0]
    piece.name, piece.color = "White cotton tee", "white"
    session.add_all([piece, Item(name="Old tee", category=piece.category, color="white")])
    session.commit()
    card = client.get(f"/buy/pieces/{piece.id}/card").text
    assert "You own one like this" in card and "Old tee" in card and 'data-act="own"' in card
    assert "You own one like this" in client.get("/buy/decide").text
    look = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "own-hint" in look and "Use mine" in look


def test_things_of_another_style_are_not_like_mine():
    def same(name, own, category="shoes", colour="brown"):
        piece = InspirationPiece(name=name, color=colour, category=category, inspiration_id=1)
        return likely_same(piece, Item(name=own, color=colour, category=category))

    assert not same("Leather harness boots", "Western boots with Cuban heel")
    assert same("Leather boots", "Western boots with Cuban heel")
    assert not same("Diamond stud earring", "Small hoop earring", "accessory", "silver")
    assert not same("Striped shirt", "Plaid flannel shirt", "top", "blue")
    assert not same("Sleeveless T-shirt", "Knitted T-shirt", "top", "navy")
    assert not same("Cotton zip jacket", "Leather zip jacket", "outerwear", "black")


def test_buying_one_after_all_puts_it_on_the_list(client, session):
    piece = add_pieces(session, 1)[0]
    item = Item(name="Old tee", category=piece.category, color="white")
    session.add(item)
    session.commit()
    url = f"/inspirations/pieces/{piece.id}/owned"
    client.post(url, data={"item_id": item.id}, headers=HTMX)
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert '<input type="hidden" name="to" value="want"><button class="ghost small">Buy one' in page
    done = event_of(client.post(url, data={"to": "want"}, headers=HTMX))
    session.expire_all()
    assert piece.decision == Decision.WANT and done["text"] == f"Wanted: {piece.name}"
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "You own one like this" not in page and "Use mine" in page


def test_searches_and_photo_checks_leave_out_clothes_for_children(client, session):
    from tests.helpers import FakeAI
    from wardrobe import photo_check, shopping
    from wardrobe.config import get_settings

    piece = add_pieces(session, 1)[0]
    check = photo_check.prepare(piece, [], get_settings().data_dir / "piece.jpg")
    photo_check.judge(check, FakeAI(photo_check.PhotoCheck(verdicts=[])))
    assert "children" in check.prompt and "Only clothes for adults" in shopping.RULES
