from types import SimpleNamespace

import pytest
from sqlmodel import select

from tests.helpers import FakeAI, png_bytes
from wardrobe import ai, config
from wardrobe.ai import AIError
from wardrobe.inspirations import Box, DetectedPiece, LookAnalysis
from wardrobe.models import Category, Inspiration, InspirationPiece, Item
from wardrobe.storage import media_file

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


@pytest.fixture
def fake_ai(monkeypatch):
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    config.get_settings.cache_clear()
    fake = FakeAI(answer=ANALYSIS)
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

    page = client.get(f"/inspirations/{insp.id}").text
    assert "Navy New York Yankees baseball cap" in page
    assert "Re-analyse" in page


def test_reanalyse_replaces_pieces_and_crops(client, session, fake_ai):
    insp_id = inspiration_id(upload(client))
    old_crop = session.get(Inspiration, insp_id).pieces[0].crop
    client.post(f"/inspirations/{insp_id}/analyze")
    session.expire_all()
    pieces = session.get(Inspiration, insp_id).pieces
    assert len(pieces) == 2
    assert not media_file(old_crop).exists()


def test_ai_error_is_shown(client, monkeypatch):
    monkeypatch.setattr(ai, "get_ai", lambda: FakeAI(error=AIError("quota exceeded")))
    response = upload(client)
    assert "error=quota+exceeded" in response.headers["location"]
    assert "quota exceeded" in client.get(response.headers["location"]).text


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
