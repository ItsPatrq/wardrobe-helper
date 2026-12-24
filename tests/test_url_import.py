import json

import httpx
import pytest
from sqlmodel import select

from tests.helpers import png_bytes
from tests.test_inspirations import fake_ai  # noqa: F401  (fixture)
from wardrobe import cli, url_import
from wardrobe.models import Inspiration
from wardrobe.storage import media_file
from wardrobe.url_import import (
    URLImportError,
    import_from_url,
    instagram_post,
    largest_from_srcset,
    parse_instagram_embed,
    parse_page,
    selected_photo,
)

POST = "https://www.instagram.com/p/AbC123_x/"
EMBED = """
<div class="Embed">
  <a class="UsernameText">some.stylist</a>
  <img class="EmbeddedMediaImage" src="https://cdn.example/small.jpg"
       srcset="https://cdn.example/640.jpg 640w, https://cdn.example/1080.jpg 1080w">
  <div class="Caption"><a class="CaptionUsername">some.stylist</a>
    Sunday fit — cap @newera, sweats @arket <div class="CaptionComments">View all 12 comments</div>
  </div>
</div>
"""


def carousel_embed(urls: list[str]) -> str:
    """Embed page whose slides sit in JSON escaped twice inside a script, like Instagram's."""
    edges = [{"node": {"shortcode": f"S-{i}", "display_url": u}} for i, u in enumerate(urls)]
    data = json.dumps({"edge_sidecar_to_children": {"edges": edges}}).replace("/", "\\/")
    return f"<script>s.handle({json.dumps(data)});</script>" + EMBED


SLIDES = [f"https://cdn.example/slide-{i}.jpg?sig=a%3D&x=1" for i in range(3)]
SHOP_PAGE = """
<html><head>
<meta property="og:image" content="/look-1.jpg">
<meta property="og:image" content="https://shop.example/look-2.jpg">
<meta name="twitter:image" content="https://shop.example/look-1.jpg">
<meta property="og:description" content="Autumn lookbook">
</head></html>
"""


def site(routes: dict[str, tuple[int, str, bytes | str]]):
    """Fake web: maps URL to (status, content type, body); everything else is 404."""
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append(url)
        status, kind, body = routes.get(url, (404, "text/html", "missing"))
        return httpx.Response(status, headers={"content-type": kind}, content=body)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return client, requested


def forget_imports(session) -> None:
    """Drop imported looks (keeping their photos) so the same link can be imported again."""
    for inspiration in session.exec(select(Inspiration)).all():
        session.delete(inspiration)
    session.commit()


def image(color=(10, 20, 30)):
    return (200, "image/png", png_bytes((120, 200), color))


INSTAGRAM = {
    f"{POST}embed/captioned/": (200, "text/html", EMBED),
    "https://cdn.example/1080.jpg": image(),
}


@pytest.fixture
def instagram():
    return site(INSTAGRAM)


@pytest.mark.parametrize(("url", "app_agent"), [(POST, True), ("https://shop.example/x", False)])
def test_instagram_is_fetched_without_a_browser_user_agent(session, monkeypatch, url, app_agent):
    """Instagram answers browser agents with a login shell that has no photo."""
    agents = []

    def client_for(user_agent):
        agents.append(user_agent)
        return site({})[0]

    monkeypatch.setattr(url_import, "http_client", client_for)
    with pytest.raises(URLImportError):
        import_from_url(session, url)
    assert (agents == [url_import.APP_USER_AGENT]) is app_agent


def test_instagram_links_are_recognised():
    assert instagram_post("https://www.instagram.com/p/AbC123_x/?igsh=xyz") == ("p", "AbC123_x")
    assert instagram_post("https://instagram.com/someone/reel/Zz9/") == ("reel", "Zz9")
    assert instagram_post("https://www.instagram.com/reels/Zz9/") == ("reel", "Zz9")
    assert instagram_post("https://www.instagram.com/someone/") is None
    assert instagram_post("https://example.com/p/AbC/") is None


def test_parsers():
    post = parse_instagram_embed(EMBED)
    assert post.images == ["https://cdn.example/1080.jpg"]
    assert post.notes == "@some.stylist: Sunday fit — cap @newera, sweats @arket"
    assert largest_from_srcset("a.jpg 320w, b.jpg") == "a.jpg"
    assert parse_instagram_embed(carousel_embed(SLIDES)).images == SLIDES
    assert [selected_photo(f"{POST}?img_index={v}") for v in ("3", "0", "x")] == [2, 0, 0]

    page = parse_page(SHOP_PAGE, "https://shop.example/lookbook")
    assert page.images == ["https://shop.example/look-1.jpg", "https://shop.example/look-2.jpg"]
    assert page.caption == "Autumn lookbook"


def test_instagram_post_is_saved_with_source_and_caption(session, instagram):
    client, requested = instagram
    (insp,) = import_from_url(session, POST + "?igsh=abc", client=client)
    assert insp.source == POST
    assert "@newera" in insp.notes
    assert media_file(insp.photo).exists()
    assert requested == [f"{POST}embed/captioned/", "https://cdn.example/1080.jpg"]


def test_caption_is_passed_to_ai_analysis(session, instagram, fake_ai):  # noqa: F811
    from wardrobe.look import process_one

    (insp,) = import_from_url(session, POST, client=instagram[0])
    process_one(session, insp, fake_ai)
    assert insp.title == "Sporty casual"
    assert "@newera" in fake_ai.calls[0]["instructions"]


def test_carousel_every_photo_or_the_linked_slide(session):
    client, _ = site(
        {f"{POST}embed/captioned/": (200, "text/html", carousel_embed(SLIDES))}
        | {url: image((40 * i, 0, 0)) for i, url in enumerate(SLIDES)}
    )
    every = import_from_url(session, f"{POST}?img_index=1", every_photo=True, client=client)
    assert len(every) == 3 and len({i.photo for i in every}) == 3
    photos = [i.photo for i in every]
    forget_imports(session)
    (second,) = import_from_url(session, f"{POST}?img_index=2", client=client)
    assert media_file(second.photo).read_bytes() == media_file(photos[1]).read_bytes()
    forget_imports(session)
    (first,) = import_from_url(session, f"{POST}?img_index=9", client=client)
    assert media_file(first.photo).read_bytes() == media_file(photos[0]).read_bytes()


def test_instagram_falls_back_to_open_graph(session):
    client, _ = site(
        {
            POST: (200, "text/html", '<meta property="og:image" content="https://cdn.ex/a.jpg">'),
            "https://cdn.ex/a.jpg": image(),
        }
    )
    (insp,) = import_from_url(session, "instagram.com/p/AbC123_x", client=client)
    assert insp.source == POST


def test_every_photo_of_a_page(session):
    client, _ = site(
        {
            "https://shop.example/lookbook": (200, "text/html", SHOP_PAGE),
            "https://shop.example/look-1.jpg": image(),
            "https://shop.example/look-2.jpg": image((90, 90, 90)),
        }
    )
    first = import_from_url(session, "https://shop.example/lookbook", client=client)
    assert len(first) == 1
    with pytest.raises(url_import.AlreadyImported):
        import_from_url(session, "https://shop.example/lookbook", client=client)
    forget_imports(session)
    both = import_from_url(
        session, "https://shop.example/lookbook", "my note", every_photo=True, client=client
    )
    assert [i.notes for i in both] == ["my note", "my note"]


def test_direct_image_link(session):
    client, _ = site({"https://img.example/x.png": image()})
    (insp,) = import_from_url(session, "https://img.example/x.png", client=client)
    assert insp.source == "https://img.example/x.png"


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://example.com/x.jpg", r"http\(s\) link"),
        (POST, "private or removed"),
        ("https://shop.example/empty", "No photo found"),
    ],
)
def test_failures_are_explained(session, url, message):
    client, _ = site({"https://shop.example/empty": (200, "text/html", "<html></html>")})
    with pytest.raises(URLImportError, match=message):
        import_from_url(session, url, client=client)
    assert session.exec(select(Inspiration)).first() is None


def test_partial_carousel_failure_removes_downloaded_photos(session):
    client, _ = site(
        {
            "https://shop.example/lookbook": (200, "text/html", SHOP_PAGE),
            "https://shop.example/look-1.jpg": image(),
            "https://shop.example/look-2.jpg": (200, "text/html", "not an image"),
        }
    )
    with pytest.raises(URLImportError, match="not an image"):
        import_from_url(session, "https://shop.example/lookbook", every_photo=True, client=client)
    assert not list(media_file("inspirations").glob("*.jpg"))


def test_import_page(client, session, monkeypatch):
    monkeypatch.setattr(url_import, "http_client", lambda user_agent: site(INSTAGRAM)[0])
    response = client.post("/inspirations/import", data={"url": POST}, follow_redirects=False)
    insp = session.exec(select(Inspiration)).one()
    assert response.headers["location"] == f"/inspirations/{insp.id}"
    page = client.get(f"/inspirations/{insp.id}").text
    assert f'<a href="{POST}"' in page

    again = client.post("/inspirations/import", data={"url": POST}, follow_redirects=False)
    assert again.headers["location"].startswith("/inspirations?source=")
    assert "already saved this post" in client.get(again.headers["location"]).text
    assert len(session.exec(select(Inspiration)).all()) == 1

    response = client.post("/inspirations/import", data={"url": "https://nope.example/"})
    assert "Import failed: Could not download https://nope.example/" in response.text


def test_cli_import_url(session, monkeypatch, capsys):
    monkeypatch.setattr(url_import, "http_client", lambda user_agent: site(INSTAGRAM)[0])
    cli.main(["import-url", POST, "https://nope.example/"])
    out = capsys.readouterr().out
    assert "as inspiration #1" in out and "Skipped https://nope.example/" in out


def test_reel_video_is_kept_and_transcribed_into_the_search(session, monkeypatch, ai_on):
    from tests.helpers import FakeAI
    from wardrobe import look, transcribe
    from wardrobe.inspirations import LookAnalysis
    from wardrobe.models import Inspiration
    from wardrobe.url_import import first_video

    html = 'x "video_url\\":\\"https:\\\\/\\\\/cdn.example\\\\/reel.mp4\\" y'
    assert first_video(html) == "https://cdn.example/reel.mp4"
    insp = Inspiration(photo="inspirations/x.jpg", notes="@someone: summer fit",
                       video_url="https://cdn.example/reel.mp4")  # fmt: skip
    session.add(insp)
    session.commit()
    monkeypatch.setattr(transcribe, "available", lambda: True)
    monkeypatch.setattr(transcribe, "transcribe_url", lambda url: "the tank is from Arket")
    fake = FakeAI(answer=LookAnalysis(title="Summer", summary="", style_tags=[], pieces=[]))
    monkeypatch.setattr(look, "analyze", lambda s, i, ai: ai.extract(LookAnalysis, i.post_text))
    look.process_one(session, insp, fake)
    assert insp.transcript == "the tank is from Arket"
    assert "Said in the video: the tank is from Arket" in fake.calls[0]["instructions"]
