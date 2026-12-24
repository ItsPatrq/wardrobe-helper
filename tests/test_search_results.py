"""What searches found, their true usage, searching a look deeper, and comparing by kind."""

import time

import pytest
from sqlalchemy import text

from tests.helpers import FakeAI
from tests.test_ux import add_look, offer
from wardrobe import ai as ai_module
from wardrobe import db, jobs, kinds, limits, look, results, shopping
from wardrobe.ai import LimitReached
from wardrobe.buying import buy_rows, to_decide
from wardrobe.models import (
    BodyProfile,
    Category,
    Decision,
    Inspiration,
    InspirationPiece,
    JobRecord,
)


def belt(n: int, **values) -> InspirationPiece:
    return InspirationPiece(name=f"Leather belt, no {n}", category=Category.ACCESSORY, **values)


def tee(name="White tee", **values) -> InspirationPiece:
    values = {"sources_checked": "Allegro"} | values
    return InspirationPiece(name=name, category=Category.TOP, **values)


def looks_with_belts(session, count: int = 4) -> list[InspirationPiece]:
    pieces = []
    for n in range(count):
        piece = add_look(session, belt(n)).pieces[0]
        session.add(offer(piece, f"https://a.pl/belt{n}", 50.0 + n))
        pieces.append(piece)
    session.commit()
    return pieces


# ---- Usage ----


def test_a_queued_job_is_charged_from_its_turn(client):
    limits.record({"unifiedWindows": {"five_hour": {"utilization": 0.10, "resetsAt": 5}}})
    first, second, third = (
        jobs.start("search (thorough)", str(n), "/", piece_id=n) for n in range(1, 4)
    )

    def use(share):
        return lambda: limits.record(
            {"unifiedWindows": {"five_hour": {"utilization": share, "resetsAt": 5}}}
        )

    jobs.run_as(first, use(0.25))
    jobs.run_as(second, use(0.35))
    jobs.cancel(third.id)
    assert first.used_five_hour == pytest.approx(15)
    assert second.used_five_hour == pytest.approx(10)
    assert third.used_five_hour is None and third.stage == "cancelled" and not third.active
    assert "cancelled before it started" in client.get("/searches").text


def test_old_usage_of_a_queue_is_shared_out_once(client, session):
    # started together; the window was reset between the second and the third
    ends = [(100.0, 20.0, "done"), (200.0, 35.0, "done"), (300.0, 12.0, "done"),
            (400.0, 20.0, "cancelled"), (400.1, 20.0, "cancelled")]  # fmt: skip
    for n, (finished, used, stage) in enumerate(ends):
        session.add(JobRecord(pid=7, kind="search (thorough)", piece_id=n + 1, stage=stage,
                              started=0.0 + n / 10, finished=finished,
                              used_five_hour=used))  # fmt: skip
    session.add(JobRecord(pid=7, kind="search (thorough)", piece_id=9, stage="done",
                          started=5000.0, finished=5100.0, used_five_hour=9.0))  # fmt: skip
    session.commit()
    db.repair_usage(db.get_engine())
    with db.get_engine().connect() as connection:
        rows = connection.execute(text("SELECT started, used_five_hour FROM jobrecord ORDER BY id"))
        found = [tuple(row) for row in rows]
    assert found == [(0.0, 20.0), (100.0, 15.0), (200.0, 12.0), (300.0, 8.0), (400.1, None),
                     (5000.0, 9.0)]  # fmt: skip


# ---- What a search found ----


def run_search(session, piece, found, monkeypatch):
    """Search ``piece``; the pretended search adds the ``found`` offers: (url, price)."""

    def search(session, piece, ai, mode):
        time.sleep(0.01)
        session.add_all(offer(piece, url, price) for url, price in found)
        session.commit()

    monkeypatch.setitem(look.PIECE_SEARCHES, "search", search)
    monkeypatch.setattr(ai_module, "get_ai", lambda: FakeAI())
    job = look.start_piece_search(piece, "search", "thorough")
    look.search_piece(job.id, piece.id, "search", "thorough")
    return job


def test_a_search_says_what_changed(client, session, monkeypatch, ai_on):
    piece = add_look(session, tee()).pieces[0]
    job = run_search(session, piece, [("https://a.pl/1", 100.0)], monkeypatch)
    assert results.outcome(job) == "found"
    assert results.sentence(job).startswith("Found one: 100.00")
    assert results.sentence(job).endswith("1 new offer")
    job = run_search(session, piece, [("https://a.pl/2", 40.0)], monkeypatch)
    assert results.outcome(job) == "cheaper" and "was 100.00" in results.sentence(job)
    record = session.get(JobRecord, job.id)
    assert (record.price_before, record.price_after, record.new_offers) == (100.0, 40.0, 1)
    job = run_search(session, piece, [("https://a.pl/3", 90.0)], monkeypatch)
    assert results.outcome(job) == "same" and "Best buy stays 40.00" in results.sentence(job)


def test_the_owners_pick_stays_and_a_cheaper_one_is_named(client, session, monkeypatch, ai_on):
    piece = add_look(session, tee()).pieces[0]
    picked = offer(piece, "https://a.pl/pick", 80.0)
    session.add(picked)
    session.commit()
    piece.chosen_id = picked.id
    session.commit()
    job = run_search(session, piece, [("https://a.pl/2", 40.0)], monkeypatch)
    assert results.sentence(job).startswith("Your pick stays. A cheaper one: 40.00")


def test_good_news_leads_to_the_pieces_until_they_are_decided(client, session, monkeypatch, ai_on):
    piece = add_look(session, tee()).pieces[0]
    other = add_look(session, tee(name="Other tee")).pieces[0]
    session.add(offer(other, "https://a.pl/other", 30.0))
    session.commit()
    run_search(session, piece, [("https://a.pl/1", 100.0)], monkeypatch)
    home = client.get("/").text
    assert "1 search finished" in home and "1 found" in home and "/buy/decide?found=1" in home
    page = client.get("/buy/decide?found=1").text
    assert f'data-queue="[{piece.id}]"' in page and "Found one: 100.00" in page
    look_page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "Found one: 100.00" in look_page and "badge new" in look_page
    client.post(f"/buy/pieces/{piece.id}/decision", data={"to": "want"})
    assert "/buy/decide?found=1" not in client.get("/").text
    assert "Found one" not in client.get(f"/inspirations/{piece.inspiration_id}").text


# ---- Searching a look deeper ----


def test_a_thorough_search_of_a_look_leaves_out_what_is_done(client, session, monkeypatch, ai_on):
    inspiration = add_look(
        session, tee(searched_with="thorough"), tee(name="Quick one", searched_with="quick"),
        tee(name="Not wanted", decision=Decision.SKIP),
        tee(name="Never searched", sources_checked=""),
    )  # fmt: skip
    queued = []
    monkeypatch.setattr(look, "start_queue", lambda pieces, *how: queued.append(
        ([p.name for p in pieces], how)))  # fmt: skip
    page = client.get(f"/inspirations/{inspiration.id}").text
    assert "1 of 4 pieces searched thoroughly" in page
    assert "Search the other 2 thoroughly" in page
    client.post(f"/inspirations/{inspiration.id}/shop", data={"mode": "thorough"})
    assert queued == [(["Quick one", "Never searched"], ("search", "thorough"))]
    assert "Not searched thoroughly" in client.get("/inspirations").text
    assert "1 of 4 thorough" in client.get("/inspirations?show=shallow").text


def test_a_quick_search_does_not_undo_a_thorough_one(client, session, ai_on):
    piece = add_look(session, tee(searched_with="thorough")).pieces[0]
    shopping.find_products(session, piece, FakeAI(shopping.ProductSearch(
        products=[], checked_sources=["Ceneo"], search_terms=[])))  # fmt: skip
    assert piece.searched_with == "thorough"


def test_searching_a_look_waits_for_the_usage_limit(client, session, monkeypatch, ai_on):
    inspiration = add_look(session, tee(sources_checked=""))
    empty = shopping.ProductSearch(products=[], checked_sources=["Ceneo"], search_terms=[])
    answers = [LimitReached("usage limit"), empty]

    def answer(prompts, *_):
        found = answers.pop(0)
        if isinstance(found, Exception):
            raise found
        return found

    paused = []
    monkeypatch.setattr(look, "run_search", answer)
    monkeypatch.setattr(
        look, "pause_for_limit", lambda job, message: paused.append(message) or True
    )
    monkeypatch.setattr(ai_module, "get_ai", lambda: FakeAI())
    look.process([inspiration.id])
    session.refresh(inspiration)
    assert paused and not answers and inspiration.status_detail == ""


# ---- Similar pieces ----


def test_similar_pieces_are_decided_together_and_undone(client, session):
    pieces = looks_with_belts(session)
    single = add_look(session, tee()).pieces[0]
    session.add(offer(single, "https://a.pl/tee", 20.0))
    session.commit()
    assert "Compare similar pieces · 4" in client.get("/buy").text
    page = client.get("/buy/kinds").text
    assert "4 belts" in page and "Skip all 4" in page
    ids = [p.id for p in pieces]
    answer = client.post("/buy/kinds", data={"kind": "belt", "shown": ids, "piece_id": ids[:1]})
    assert "Belts: 1 wanted, 3 skipped" in answer.text and "Similar pieces are done" in answer.text
    session.expire_all()
    assert [p.decision for p in pieces] == [Decision.WANT] + [Decision.SKIP] * 3
    undo = {"kind": "belt", "ids": ",".join(map(str, ids)), "want": str(ids[0]), "later": "watch"}
    back = client.post("/buy/kinds/undo", data=undo).text
    assert back.count(" checked") == 1 and 'name="later" value="watch"' in back
    session.expire_all()
    assert {p.decision for p in pieces} == {Decision.NONE}
    done = client.get("/buy/kinds?later=belt").text
    assert "Go through the kind left for later" in done and "Decide the 1 other one by one" in done
    assert f'data-queue="[{single.id}]"' in client.get("/buy/decide?others=1").text


def test_a_piece_decided_meanwhile_keeps_its_decision(client, session):
    pieces = looks_with_belts(session)
    pieces[0].decision = Decision.WANT
    session.commit()
    client.post("/buy/kinds", data={"kind": "belt", "shown": [p.id for p in pieces]})
    session.expire_all()
    assert [p.decision for p in pieces] == [Decision.WANT] + [Decision.SKIP] * 3


def test_a_skipped_kind_is_not_searched_until_allowed_again(client, session, monkeypatch, ai_on):
    pieces = looks_with_belts(session)
    client.post("/buy/kinds", data={"kind": "belt", "shown": [p.id for p in pieces], "mute": "1"})
    assert session.get(BodyProfile, 1).muted_kinds == "belt"
    inspiration = add_look(session, belt(9), tee(sources_checked=""))
    searched = []

    def search(prompts, *_):
        searched.append(prompts[0])
        return shopping.ProductSearch(products=[], checked_sources=["Ceneo"], search_terms=[])

    monkeypatch.setattr(look, "run_search", search)
    monkeypatch.setattr(ai_module, "get_ai", lambda: FakeAI())
    look.process([inspiration.id])
    assert len(searched) == 1 and "belt" not in searched[0].split("Name")[0].lower()
    page = client.get(f"/inspirations/{inspiration.id}").text
    assert "Not searched: you skip belts" in page and "Search anyway" in page
    session.expire_all()
    assert session.get(Inspiration, inspiration.id).unsearched == 0
    assert "Kinds I skip" in client.get("/profile").text
    client.post("/profile/kinds/allow", data={"kind": "belt"})
    session.expire_all()
    assert "Kinds I skip" not in client.get("/profile").text
    assert session.get(Inspiration, inspiration.id).pieces[0].decision == Decision.NONE
    assert pieces[0].decision == Decision.SKIP  # skipped after seeing its offer


def test_saving_sizes_keeps_the_skipped_kinds(client, session):
    kinds.mute(session, "belt")
    client.post("/profile", data={"size_general": "S"})
    session.expire_all()
    assert kinds.muted_kinds(session) == ["belt"]


@pytest.mark.parametrize(
    ("name", "kind", "text"),
    [
        ("Silver steel wristwatch", "watch", "3 watches"),
        ("Washed black baggy jeans", "jean", "3 jeans"),
        ("Black smartwatch", "watch", "3 watches"),
        ("Round sunglasses, gold", "sunglasse", "3 sunglasses"),
        ("White trainers", "sneaker", "3 sneakers"),
        ("Silver ear cuff", "earring", "3 earrings"),
        ("Black acetate rectangular optical glasses", "glasse", "3 glasses"),
        ("Dark leather Chelsea / ankle boots", "boot", "3 boots"),
        ("On Cloudmonster chunky running shoes", "sneaker", "3 sneakers"),
        ("Black crossbody sling / belt bag", "bag", "3 bags"),
        ("Beaded and leather cord bracelet stack", "bracelet", "3 bracelets"),
        ("Slim-fit pale grey / off-white cotton T-shirt", "t-shirt", "3 T-shirts"),
        ("White ribbed tank top", "tank top", "3 tank tops"),
        ("Straw hat (wide brim)", "hat", "3 hats"),
    ],
)
def test_kinds_have_everyday_names(name, kind, text):
    piece = InspirationPiece(name=name)
    assert kinds.kind_of(piece) == kind and kinds.counted(3, kind) == text


# ---- The piece outlined ----


def test_a_small_piece_is_shown_with_its_surroundings(client, session, monkeypatch):
    from wardrobe import web

    monkeypatch.setattr(web, "photo_size", lambda path: (1000, 1000))
    place = {"box_left": 0.5, "box_top": 0.5, "box_right": 0.6, "box_bottom": 0.55}
    small = add_look(session, tee(**place)).pieces[0]
    large = add_look(session, tee(name="Big", **{**place, "box_right": 0.99})).pieces[0]
    assert web.close_up(small)["view"] == "400 450 300 150"
    assert web.close_up(large) is not None  # wide but flat: still little of the photo
    assert web.close_up(add_look(session, tee()).pieces[0]) is None
    session.add(offer(small, "https://a.pl/s", 10.0))
    session.commit()
    row = next(r for r in to_decide(buy_rows(session)) if r.piece.id == small.id)
    page = client.get(f"/buy/pieces/{row.piece.id}/card").text
    assert 'class="ring"' in page and 'data-box="0.5000,0.5000,0.6000,0.5500"' in page
