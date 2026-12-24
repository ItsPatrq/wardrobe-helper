import pytest
from sqlmodel import select

from tests.helpers import FakeAI
from wardrobe import ai, config
from wardrobe.models import Category, ChatMessage, Item, Outfit, Product
from wardrobe.web import link_items


@pytest.fixture
def fake_ai(monkeypatch):
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("WARDROBE_OWNER_SIZES", "M tops, EU 41 shoes")
    config.get_settings.cache_clear()
    fake = FakeAI(reply="Wear #1 with your chinos.")
    monkeypatch.setattr(ai, "get_ai", lambda: fake)
    return fake


def test_chat_uses_full_context_and_keeps_history(client, session, fake_ai):
    tee = Item(name="White tee", category=Category.TOP, color="white")
    session.add(tee)
    session.add(Outfit(name="Sunday", rating=5, items=[tee]))
    session.add(
        Product(
            url="https://s/x", title="Samba", shop="s", price=300, currency="PLN", highest_price=400
        )
    )
    session.commit()

    location = client.post(
        "/stylist", data={"message": "What for a date?"}, follow_redirects=False
    ).headers["location"]
    page = client.get(location).text
    assert 'href="/wardrobe/1">White tee</a>' in page and "What for a date?" in page

    system = fake_ai.calls[0]["system"]
    assert "#1 White tee" in system and "Sunday (5/5)" in system
    assert "Samba at s: 300" in system and "EU 41 shoes" in system

    client.post(location, data={"message": "And shoes?"})
    assert [m["role"] for m in fake_ai.calls[1]["messages"]] == ["user", "assistant", "user"]
    assert len(session.exec(select(ChatMessage)).all()) == 4

    assert "What for a date?" in client.get("/stylist").text
    client.post(f"{location}/delete")
    assert session.exec(select(ChatMessage)).first() is None


def test_chat_without_ai_explains(client):
    page = client.post("/stylist", data={"message": "What for a wedding?"}).text
    assert "AI is not configured" in page and ">What for a wedding?</textarea>" in page
    assert "Conversation" not in client.get("/stylist").text.split("Past conversations")[1]
    assert "needs an AI provider" in client.get("/stylist").text


def test_link_items_escapes_html(client):
    assert str(link_items("<b>#3</b>")) == '&lt;b&gt;<a href="/wardrobe/3">#3</a>&lt;/b&gt;'
