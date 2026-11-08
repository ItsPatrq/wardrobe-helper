import io

import pytest
from PIL import Image
from sqlmodel import select

from tests.helpers import FakeAI, png_bytes
from wardrobe import ai, config
from wardrobe.models import (
    Category,
    Formality,
    Inspiration,
    InspirationPiece,
    Item,
    Outfit,
    OutfitItem,
    Season,
)
from wardrobe.outfits import OutfitIdea, OutfitIdeas, assess, suggest


def item(name, category, color="", **kw):
    return Item(name=name, category=category, color=color, **kw)


@pytest.fixture
def wardrobe_items(session):
    items = [
        item("White tee", Category.TOP, "white"),
        item("Red hoodie", Category.TOP, "red"),
        item("Grey sweatpants", Category.BOTTOM, "heather grey"),
        item("Navy chinos", Category.BOTTOM, "navy", formality=Formality.SMART_CASUAL),
        item("White sneakers", Category.SHOES, "white"),
        item("Wool coat", Category.OUTERWEAR, "camel", season=Season.AUTUMN_WINTER),
        item("Navy cap", Category.HEADWEAR, "navy"),
    ]
    session.add_all(items)
    session.commit()
    return {i.name: i for i in items}


def test_assess_explains_colour_and_completeness(wardrobe_items):
    w = wardrobe_items
    good = assess([w["Red hoodie"], w["Grey sweatpants"], w["White sneakers"]])
    assert any("One accent colour (red)" in n for n in good.notes)
    incomplete = assess([w["White tee"]])
    assert incomplete.score < good.score
    assert "Missing bottoms." in incomplete.notes and "Missing shoes." in incomplete.notes

    loud = [
        item("a", Category.TOP, "red"),
        item("b", Category.BOTTOM, "green"),
        item("c", Category.SHOES, "yellow"),
    ]
    assert any("Three or more" in n for n in assess(loud).notes)

    clash = [
        item("Suit", Category.TOP, formality=Formality.FORMAL),
        item("Shorts", Category.BOTTOM, formality=Formality.SPORT),
    ]
    assert any("Formality clash" in n for n in assess(clash).notes)


def test_suggest_combines_slots_and_adds_coat_in_winter(wardrobe_items):
    combos = suggest(list(wardrobe_items.values()))
    assert combos and all(len(s.items) == 3 for s in combos)
    assert len({s.items[0].id for s in combos}) == len(combos)  # one per top

    winter = suggest(list(wardrobe_items.values()), season=Season.AUTUMN_WINTER)
    assert all(s.items[-1].name == "Wool coat" for s in winter)
    assert suggest([wardrobe_items["White tee"]]) == []


def test_build_preview_rate_wear_delete(client, session, wardrobe_items):
    ids = [wardrobe_items[n].id for n in ("White tee", "Grey sweatpants", "White sneakers")]
    response = client.post(
        "/outfits", data={"item_id": ids, "name": "Easy Sunday"}, follow_redirects=False
    )
    outfit_id = int(response.headers["location"].rsplit("/", 1)[1])
    outfit = session.get(Outfit, outfit_id)
    assert [i.name for i in outfit.items] == ["White tee", "Grey sweatpants", "White sneakers"]

    page = client.get(f"/outfits/{outfit_id}").text
    assert "Easy Sunday" in page and "All neutral colours" in page

    image = Image.open(io.BytesIO(client.get(f"/outfits/{outfit_id}/preview.png").content))
    assert image.size == (600, 900)
    assert client.get("/outfits/preview.png", params={"item_id": ids}).status_code == 200

    client.post(f"/outfits/{outfit_id}/rate", data={"rating": 4})
    client.post(f"/outfits/{outfit_id}/worn")
    session.expire_all()
    assert session.get(Outfit, outfit_id).rating == 4
    assert session.get(Item, ids[0]).times_worn == 1

    assert "Easy Sunday" in client.get("/outfits").text
    assert "checked" in client.get("/outfits/new", params={"item_id": ids}).text
    client.post(f"/outfits/{outfit_id}/delete")
    session.expire_all()
    assert session.get(Outfit, outfit_id) is None


def test_preview_uses_item_photos(client, session):
    location = client.post(
        "/wardrobe",
        data={"name": "Red tee", "category": "top"},
        files={"photo": ("t.png", png_bytes((200, 200), (220, 0, 0)), "image/png")},
        follow_redirects=False,
    ).headers["location"]
    item_id = int(location.rsplit("/", 1)[1])
    data = client.get("/outfits/preview.png", params={"item_id": [item_id]}).content
    image = Image.open(io.BytesIO(data)).convert("RGB")
    assert image.getpixel((300, 300))[0] > 200 and image.getpixel((300, 300))[1] < 40


def test_deleting_item_removes_it_from_outfits(client, session, wardrobe_items):
    tee = wardrobe_items["White tee"]
    session.add(Outfit(name="x", items=[tee, wardrobe_items["Grey sweatpants"]]))
    session.commit()
    client.post(f"/wardrobe/{tee.id}/delete")
    assert session.exec(select(OutfitItem).where(OutfitItem.item_id == tee.id)).first() is None


def test_rule_suggestions_page(client, wardrobe_items):
    page = client.get("/outfits/suggest", params={"season": "spring-summer"}).text
    assert "Rule-based combinations" in page and "Save outfit" in page


def test_ai_suggestions_only_use_owned_items(client, wardrobe_items, monkeypatch):
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    config.get_settings.cache_clear()
    w = wardrobe_items
    fake = FakeAI(
        answer=OutfitIdeas(
            outfits=[
                OutfitIdea(
                    name="Smart casual",
                    item_ids=[w["White tee"].id, w["Navy chinos"].id, 9999],
                    why="Crisp and simple.",
                ),
                OutfitIdea(name="Ghost", item_ids=[12345], why="nothing real"),
            ]
        )
    )
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    page = client.post("/outfits/suggest/ai", data={"wish": "office"}).text
    assert "Smart casual" in page and "Crisp and simple." in page and "Ghost" not in page
    assert f"#{w['White tee'].id} White tee" in fake.calls[0]["instructions"]
    assert "<request>office</request>" in fake.calls[0]["instructions"]


def test_recreate_inspiration(client, session, wardrobe_items):
    insp = Inspiration(photo="i.jpg", title="Sporty casual")
    insp.pieces = [
        InspirationPiece(name="Grey wide-leg sweatpants", category=Category.BOTTOM, color="grey"),
        InspirationPiece(name="Gold chain", category=Category.ACCESSORY, color="gold"),
    ]
    session.add(insp)
    session.commit()
    location = client.post(f"/outfits/from-inspiration/{insp.id}", follow_redirects=False).headers[
        "location"
    ]
    outfit = session.get(Outfit, int(location.rsplit("/", 1)[1]))
    assert [i.name for i in outfit.items] == ["Grey sweatpants"]
    assert outfit.inspiration_id == insp.id and "No match yet for 1 piece(s)." in outfit.notes


def test_saving_empty_outfit_explains(client):
    response = client.post("/outfits", data={"name": "x"}, follow_redirects=False)
    assert "Pick+at+least+one+item" in response.headers["location"]
    assert "Pick at least one item" in client.get(response.headers["location"]).text


def test_ai_suggestions_without_ai_say_so(client):
    assert "AI is not configured" in client.post("/outfits/suggest/ai", data={"wish": "x"}).text
