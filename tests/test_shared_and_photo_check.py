from sqlmodel import select

from tests.helpers import FakeAI, png_bytes
from wardrobe import ai, inspirations, look
from wardrobe.inspirations import DetectedPiece, LookAnalysis
from wardrobe.models import Category, Inspiration, InspirationPiece, Product
from wardrobe.photo_check import PhotoCheck, Verdict
from wardrobe.shared import SameItems, SharedPieces, link_shared_pieces
from wardrobe.shopping import ProductCandidate, ProductSearch, search_prompt
from wardrobe.storage import media_file


def offer(url, title="Tank", match="similar"):
    return ProductCandidate(title=title, shop="", url=url, match=match, why="", price=99.0,
                            regular_price=None, currency="PLN")  # fmt: skip


def add_look(session, *pieces, photo="inspirations/x.jpg"):
    insp = Inspiration(photo=photo, pieces=list(pieces))
    session.add(insp)
    session.commit()
    return insp


def tank(**extra):
    return InspirationPiece(name="White open-knit tank top", category=Category.TOP,
                            color="white", signature="open crochet knit", **extra)  # fmt: skip


def test_offers_without_the_signature_are_dropped(client, session, ai_on, monkeypatch):
    piece = add_look(session, tank()).pieces[0]
    assert "Signature (must-have features): open crochet knit" in search_prompt(piece)
    found = ProductSearch(products=[offer("https://a.pl/crochet"), offer("https://b.pl/plain")],
                          checked_sources=["Allegro"])  # fmt: skip
    verdicts = PhotoCheck(verdicts=[
        Verdict(offer=1, looks_alike=True, has_signature=True, reason="crochet"),
        Verdict(offer=2, looks_alike=True, has_signature=False, reason="plain jersey"),
    ])  # fmt: skip
    fake = FakeAI(answer={ProductSearch: found, PhotoCheck: verdicts})
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    client.post(f"/shopping/pieces/{piece.id}/find")
    piece = session.get(InspirationPiece, piece.id)
    session.refresh(piece)
    assert [p.url for p in piece.offers()] == ["https://a.pl/crochet"]
    plain = piece.photo_rejected[0]
    assert plain.url == "https://b.pl/plain" and plain.photo_rejection == "plain jersey"
    assert not plain.tracked
    page = client.get(f"/inspirations/{piece.inspiration_id}").text
    assert "Turned down: not like the photo (1)" in page and "plain jersey" in page
    client.post(f"/shopping/products/{plain.id}/restore")
    session.refresh(plain)
    assert plain.photo_rejection == "" and plain.tracked
    *searches, check = fake.calls
    for search in searches:  # every part of the search sees the photo
        assert search["images"] == [media_file("inspirations/x.jpg")]
    assert check["schema"] is PhotoCheck and "open crochet knit" in check["instructions"]


def test_rejected_offer_is_removed_and_never_suggested_again(client, session, ai_on):
    piece = add_look(session, tank()).pieces[0]
    session.add(Product(url="https://b.pl/plain", piece_id=piece.id))
    session.commit()
    product = session.exec(select(Product)).one()
    client.post(f"/shopping/products/{product.id}/reject")
    session.expire_all()
    piece = session.get(InspirationPiece, piece.id)
    assert piece.offers() == [] and not piece.photo_rejected[0].tracked  # hidden, not checked
    assert "https://b.pl/plain" in search_prompt(piece)
    client.post(f"/shopping/products/{product.id}/restore")  # changed their mind
    session.expire_all()
    piece = session.get(InspirationPiece, piece.id)
    assert [p.url for p in piece.offers()] == ["https://b.pl/plain"] and piece.rejected == []


def test_a_shared_piece_is_searched_once(client, session, ai_on, monkeypatch):
    first = add_look(session, tank(sources_checked="Allegro")).pieces[0]
    session.add(Product(url="https://a.pl/crochet", piece_id=first.id, price=99.0, currency="PLN"))
    second = add_look(session, tank(same_as_id=first.id), InspirationPiece(name="Linen shorts"))
    fake = FakeAI(answer=ProductSearch(products=[offer("https://c.pl/shorts")],
                                       checked_sources=["Allegro"]))  # fmt: skip
    look.process_one(session, second, fake)
    assert fake.searches and all("Linen shorts" in c["instructions"] for c in fake.searches)
    shared = session.get(InspirationPiece, second.pieces[0].id)
    assert [p.url for p in shared.offers()] == ["https://a.pl/crochet"]
    page = client.get(f"/inspirations/{second.id}").text
    assert "Same piece as in" in page and "offers found" in page and "shopped" not in page


def test_analysis_links_the_same_piece_from_another_look(client, session, ai_on, monkeypatch):
    first = add_look(session, tank()).pieces[0]
    photo = "inspirations/new.png"
    media_file(photo).parent.mkdir(parents=True, exist_ok=True)
    media_file(photo).write_bytes(png_bytes((100, 200)))
    new = add_look(session, photo=photo)
    analysis = LookAnalysis(title="Summer", summary="", style_tags=[], pieces=[
        DetectedPiece(name="White open-knit tank", category=Category.TOP, box=None,
                      same_as=first.id),
        DetectedPiece(name="Shorts", category=Category.BOTTOM, box=None, same_as=999),
        DetectedPiece(name="Nike tank", category=Category.TOP, box=None, brand_guess="Nike",
                      same_as=first.id),
    ])  # fmt: skip
    fake = FakeAI(answer=analysis)
    inspirations.analyze(session, new, fake)
    assert f"#{first.id} White open-knit tank top" in fake.calls[0]["instructions"]
    tank_piece, shorts, nike = new.pieces
    assert tank_piece.same_as_id == first.id
    assert shorts.same_as_id is None  # unknown id ignored
    assert nike.same_as_id is None  # a branded piece is not the same as an unbranded one


def test_existing_identical_pieces_are_merged(session, ai_on):
    first = add_look(session, tank()).pieces[0]
    second = add_look(session, tank()).pieces[0]
    nike = add_look(session, tank(brand_guess="Nike")).pieces[0]
    session.add_all([Product(url="https://a.pl/1", piece_id=first.id),
                     Product(url="https://a.pl/1", piece_id=second.id),
                     Product(url="https://b.pl/2", piece_id=second.id)])  # fmt: skip
    session.commit()
    groups = link_shared_pieces(
        session,
        FakeAI(answer=SharedPieces(groups=[SameItems(ids=[first.id, second.id]),
                                           SameItems(ids=[first.id, nike.id])])),
    )  # fmt: skip
    assert len(groups) == 1
    base, linked = groups[0]
    assert linked.same_as_id == base.id
    assert sorted(p.url for p in base.products) == ["https://a.pl/1", "https://b.pl/2"]
    assert linked.offers() == base.offers()


def test_a_plain_piece_only_has_to_look_alike(client, session, ai_on, monkeypatch):
    shorts = InspirationPiece(name="Cream shorts", category=Category.BOTTOM, color="cream")
    piece = add_look(session, shorts).pieces[0]
    found = ProductSearch(products=[offer("https://a.pl/1"), offer("https://b.pl/2")],
                          checked_sources=["Allegro"])  # fmt: skip
    verdicts = PhotoCheck(verdicts=[
        Verdict(offer=1, looks_alike=True, has_signature=False, reason="cream, same cut"),
        Verdict(offer=2, looks_alike=False, has_signature=False, reason="navy"),
    ])  # fmt: skip
    fake = FakeAI(answer={ProductSearch: found, PhotoCheck: verdicts})
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    client.post(f"/shopping/pieces/{piece.id}/find")
    piece = session.get(InspirationPiece, piece.id)
    session.refresh(piece)
    assert [p.url for p in piece.offers()] == ["https://a.pl/1"]
    check = next(c for c in fake.calls if c["schema"] is PhotoCheck)
    assert "only reject clear mismatches" in check["instructions"]


def test_usage_is_counted_per_look_across_threads(session, ai_on, monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from wardrobe.claude_code import CURRENT_LABEL
    from wardrobe.jobs import in_context

    CURRENT_LABEL.set("look 7")
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(in_context(lambda _: CURRENT_LABEL.get()), [1, 2])) == ["look 7"] * 2
