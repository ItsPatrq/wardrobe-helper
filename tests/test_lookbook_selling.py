from datetime import date

import pytest
from sqlmodel import select

from tests.helpers import FakeAI, png_bytes
from wardrobe import ai, config
from wardrobe.lookbook import LookFeedback
from wardrobe.models import (
    Category,
    Condition,
    Item,
    ItemStatus,
    Listing,
    ListingStatus,
    LookPhoto,
    Outfit,
)
from wardrobe.selling import ListingDraft, Valuation, heuristic_value


@pytest.fixture
def enable_ai(monkeypatch):
    def enable(answer):
        monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
        config.get_settings.cache_clear()
        fake = FakeAI(answer=answer)
        monkeypatch.setattr(ai, "get_ai", lambda: fake)
        return fake

    return enable


@pytest.fixture
def tee(session):
    item = Item(
        name="White tee",
        category=Category.TOP,
        brand="COS",
        size="M",
        purchase_price=100.0,
        purchase_date=date(2025, 1, 1),
        condition=Condition.GOOD,
    )
    session.add(item)
    session.commit()
    return item


def upload_look(client, **data):
    return client.post(
        "/lookbook",
        data={"taken_on": "2026-11-01", **data},
        files={"photo": ("me.png", png_bytes((120, 240)), "image/png")},
        follow_redirects=False,
    )


def look_id(response) -> int:
    return int(response.headers["location"].split("?")[0].rsplit("/", 1)[1])


def test_look_from_outfit_tags_items_and_counts_wear(client, session, tee):
    outfit = Outfit(name="Basic", items=[tee])
    session.add(outfit)
    session.commit()
    look = session.get(LookPhoto, look_id(upload_look(client, outfit_id=outfit.id)))
    assert [i.name for i in look.items] == ["White tee"]
    session.refresh(tee)
    assert tee.times_worn == 1
    assert "Basic" in client.get(f"/lookbook/{look.id}").text
    assert "Sunday 1 November" in client.get("/lookbook").text


def test_edit_items_feedback_and_delete(client, session, tee, enable_ai):
    lid = look_id(upload_look(client))
    client.post(f"/lookbook/{lid}", data={"item_id": [tee.id], "notes": "wedding", "rating": 4})
    session.expire_all()
    look = session.get(LookPhoto, lid)
    assert (look.notes, look.rating, [i.id for i in look.items]) == ("wedding", 4, [tee.id])

    fake = enable_ai(LookFeedback(verdict="Sharp.", works=["fit"], improve=["roll sleeves"]))
    client.post(f"/lookbook/{lid}/feedback", data={"item_id": [tee.id], "notes": "gala"})
    session.expire_all()
    look = session.get(LookPhoto, lid)
    assert "• roll sleeves" in look.ai_feedback and look.notes == "gala"  # saved before asking
    assert "#%d White tee" % tee.id in fake.calls[0]["instructions"]  # noqa: UP031

    client.post(f"/lookbook/{lid}/delete")
    session.expire_all()
    assert session.get(LookPhoto, lid) is None


def test_feedback_without_ai(client):
    response = client.post(
        f"/lookbook/{look_id(upload_look(client))}/feedback", follow_redirects=False
    )
    assert "AI+is+not+configured" in response.headers["location"]


def test_heuristic_value_uses_condition_and_age(tee):
    assert heuristic_value(tee, today=date(2025, 1, 1)) == 45.0
    assert heuristic_value(tee, today=date(2027, 1, 1)) == pytest.approx(36.0, abs=0.1)
    assert heuristic_value(Item(name="x")) is None


def test_value_offline_and_with_ai(client, session, tee, enable_ai):
    typed = {"platform": "OLX", "title": "My title", "description": "My words"}
    page = client.post(f"/selling/items/{tee.id}/value", data=typed).text
    assert "Could not look up the price" in page and "My words" in page
    session.refresh(tee)
    assert tee.estimated_value is None

    enable_ai(Valuation(low=30, high=50, suggested_price=45, reasoning="Similar COS tees."))
    page = client.post(f"/selling/items/{tee.id}/value", data=typed).text
    assert "My words" in page and 'value="45"' in page
    session.refresh(tee)
    assert tee.estimated_value == 45 and "Similar COS tees." in tee.valuation_note
    assert "45" in client.get("/selling").text


def test_listing_lifecycle_updates_item_status(client, session, tee, monkeypatch):
    monkeypatch.setenv("WARDROBE_COUNTRY", "PL")
    config.get_settings.cache_clear()
    page = client.get(f"/selling/items/{tee.id}/listing").text
    assert "COS White tee M" in page and "Vinted" in page

    location = client.post(
        f"/selling/items/{tee.id}/listing",
        data={"platform": "Vinted", "title": "COS tee", "description": "Nice", "price": "40"},
        follow_redirects=False,
    ).headers["location"]
    listing = session.exec(select(Listing)).one()
    assert "vinted.pl/items/new" in client.get(location).text

    client.post(
        location,
        data={
            "platform": "Vinted",
            "title": "COS tee",
            "price": "40",
            "url": "https://vinted.pl/x",
            "status": "posted",
        },
    )
    session.refresh(tee)
    assert tee.status == ItemStatus.LISTED
    client.post(
        location, data={"platform": "Vinted", "title": "COS tee", "price": "35", "status": "sold"}
    )
    session.expire_all()
    assert session.get(Item, tee.id).status == ItemStatus.SOLD
    assert session.get(Listing, listing.id).price == 35


def test_ai_listing_draft(client, tee, enable_ai):
    assert "Biały" not in client.get(f"/selling/items/{tee.id}/listing").text  # no AI on view
    fake = enable_ai(ListingDraft(title="Biały T-shirt COS", description="Stan dobry", price=40))
    page = client.post(f"/selling/items/{tee.id}/listing/draft", data={"platform": "OLX"}).text
    assert "Biały T-shirt COS" in page
    assert "OLX listing" in fake.calls[0]["instructions"]


def test_editing_draft_keeps_status_of_item_sold_elsewhere(session, tee):
    tee.status = ItemStatus.SOLD
    listing = Listing(item=tee, platform="OLX")
    session.add(listing)
    listing.set_status(ListingStatus.WITHDRAWN)
    assert tee.status == ItemStatus.SOLD
    listing.set_status(ListingStatus.POSTED)
    listing.set_status(ListingStatus.DRAFT)
    assert tee.status == ItemStatus.OWNED


def test_sold_items_stay_tagged_on_looks(client, session, tee):
    lid = look_id(upload_look(client))
    client.post(f"/lookbook/{lid}", data={"item_id": [tee.id]})
    tee.status = ItemStatus.SOLD
    session.commit()
    assert f'value="{tee.id}" checked' in client.get(f"/lookbook/{lid}").text
