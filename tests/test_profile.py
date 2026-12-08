from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import ai
from wardrobe.models import BodyProfile, Category, Inspiration, InspirationPiece, Product
from wardrobe.profile import sizes_for, summary
from wardrobe.shopping import ProductCandidate, ProductSearch, search_prompt

FORM = {
    "height_cm": "180", "chest_cm": "96,5", "waist_cm": "", "size_general": "M",
    "size_general_alt": "L", "size_shoes_eu": "41", "size_shoes_eu_alt": "41.5",
    "size_shoes_us": "8", "fit_notes": "relaxed trousers", "favourite_shops": "Zara, Reserved",
}  # fmt: skip


def test_profile_page_saves_sizes_and_measurements(client, session):
    page = client.get("/profile").text
    assert "Foot length" in page and "Heel against a wall" in page
    client.post("/profile", data=FORM)
    profile = session.get(BodyProfile, 1)
    session.refresh(profile)
    assert (profile.height_cm, profile.chest_cm, profile.waist_cm) == (180, 96.5, None)
    assert (profile.size_general, profile.size_shoes_eu_alt) == ("M", "41.5")
    assert 'value="180"' in client.get("/profile").text
    assert "height: 180 cm" in summary(profile) and "usual size: M" in summary(profile)


def test_sizes_depend_on_the_kind_of_piece():
    profile = BodyProfile(size_general="M", size_general_alt="L", size_shoes_eu="41",
                          size_shoes_eu_alt="41.5", size_shoes_us="8")  # fmt: skip
    assert sizes_for(profile, Category.SHOES) == "EU 41 or 41.5, US 8"
    assert sizes_for(profile, Category.TOP) == "M or L"
    assert sizes_for(profile, Category.HEADWEAR) == "one size / adjustable"
    profile.size_trousers = "W34 L34"
    assert sizes_for(profile, Category.BOTTOM) == "W34 L34 or M or L"


def test_searches_ask_for_the_owners_size_and_offers_show_it(client, session, ai_on, monkeypatch):
    client.post("/profile", data=FORM)
    shoes = InspirationPiece(name="Metcon 9", category=Category.SHOES)
    insp = Inspiration(photo="inspirations/x.jpg", pieces=[shoes])
    session.add(insp)
    session.commit()
    piece = insp.pieces[0]
    prompt = search_prompt(piece)
    assert "Owner's size: EU 41 or 41.5, US 8" in prompt
    assert "favourite shops (Zara, Reserved): check them first for alternatives" in prompt

    def offer(url, price, in_size):
        return ProductCandidate(title=url, shop="", url=url, match="exact", why="", price=price,
                                regular_price=None, currency="PLN", in_my_size=in_size)  # fmt: skip

    found = ProductSearch(products=[offer("https://a.pl/48", 299.0, False),
                                    offer("https://b.pl/41", 450.0, True)],
                          checked_sources=["Allegro"])  # fmt: skip
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(answer=found))
    client.post(f"/shopping/pieces/{piece.id}/find")
    session.expire_all()
    piece = session.get(InspirationPiece, piece.id)
    # The cheaper pair is not in the owner's size: it is listed last and not "cheapest".
    assert [p.url for p in piece.offers()] == ["https://b.pl/41", "https://a.pl/48"]
    assert piece.cheapest_original.url == "https://b.pl/41"
    page = client.get(f"/inspirations/{insp.id}").text
    assert "your size in stock" in page and "not in your size" in page
    assert session.exec(select(Product)).all()


def test_ai_context_includes_the_profile(client, session):
    from wardrobe.catalogue import owner_block

    client.post("/profile", data=FORM)
    block = owner_block()
    assert "height: 180 cm" in block and "shoes (eu): 41" in block


def test_gender_is_read_from_titles_and_urls():
    from wardrobe.models import Gender
    from wardrobe.profile import guess_gender

    assert guess_gender("Sweter damski") == Gender.WOMEN
    assert guess_gender("Women's hoodie") == Gender.WOMEN
    assert guess_gender("", "https://shop.pl/spodnie-meskie-123") == Gender.MEN
    assert guess_gender("Men's polo") == Gender.MEN
    assert guess_gender("YOURTURN UNISEX - Spodnie dresowe") == Gender.UNISEX
    assert guess_gender("Plain tee") == Gender.ANY


def test_womens_offers_are_marked_and_never_cheapest_for_a_man(client, session, ai_on, monkeypatch):
    client.post("/profile", data={**FORM, "shops_for": "men"})
    insp = Inspiration(photo="inspirations/x.jpg", pieces=[InspirationPiece(name="Grey knit")])
    session.add(insp)
    session.commit()
    piece = insp.pieces[0]
    assert "Owner shops in the men's section" in search_prompt(piece)

    def offer(url, price, title, gender=""):
        return ProductCandidate(title=title, shop="", url=url, match="exact", why="", price=price,
                                regular_price=None, currency="PLN", gender=gender)  # fmt: skip

    found = ProductSearch(products=[offer("https://a.pl/1", 99.0, "Sweter damski szary"),
                                    offer("https://b.pl/2", 199.0, "Sweter", "men")],
                          checked_sources=["Allegro"])  # fmt: skip
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(answer=found))
    client.post(f"/shopping/pieces/{piece.id}/find")
    session.expire_all()
    piece = session.get(InspirationPiece, piece.id)
    assert piece.cheapest_original.url == "https://b.pl/2"
    assert [p.url for p in piece.offers()] == ["https://b.pl/2", "https://a.pl/1"]
    page = client.get(f"/inspirations/{insp.id}").text
    assert "women&#39;s · not your section" in page or "women's · not your section" in page
