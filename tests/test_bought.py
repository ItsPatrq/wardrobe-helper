import httpx
import pytest
from sqlmodel import select

from tests.helpers import png_bytes
from wardrobe import bought
from wardrobe.models import Category, Inspiration, InspirationPiece, Item, Product
from wardrobe.storage import media_file, save_file


@pytest.fixture
def look(session, tmp_path, ai_on):
    source = tmp_path / "crop.png"
    source.write_bytes(png_bytes((50, 50), (40, 60, 30)))
    piece = InspirationPiece(
        name="Olive cargo shorts", category=Category.BOTTOM, color="olive",
        material="cotton twill", brand_guess="", crop=save_file(source, "pieces"),
    )  # fmt: skip
    insp = Inspiration(photo="inspirations/x.jpg", title="Summer mirror selfie", pieces=[piece])
    session.add(insp)
    session.commit()
    product = Product(
        url="https://shop.example/shorts", title="Brandit Savage Vintage Shorts olive",
        shop="shop.example", price=169.0, currency="PLN", piece_id=piece.id,
        image_url="https://img.example/shorts.png",
    )  # fmt: skip
    session.add(product)
    session.commit()
    return piece.id, product.id


def fake_images(monkeypatch, ok=True):
    def handler(request):
        if not ok:
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png_bytes())

    monkeypatch.setattr(
        bought, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_form_is_prefilled_from_piece_and_product(client, look):
    piece_id, product_id = look
    page = client.get(f"/wardrobe/new?product_id={product_id}").text
    assert 'value="Olive cargo shorts"' in page and "Brandit Savage Vintage" in page
    assert 'value="olive"' in page and 'value="cotton twill"' in page
    assert 'value="169.00"' in page
    assert f'name="piece_id" value="{piece_id}"' in page  # found through the product
    assert "Price tracking stops" in page


def test_bought_product_becomes_an_item_with_its_image(client, session, look, monkeypatch):
    piece_id, product_id = look
    fake_images(monkeypatch)
    response = client.post(
        "/wardrobe",
        data={"name": "Olive cargo shorts", "category": "bottom", "product_id": product_id},
        follow_redirects=False,
    )
    item = session.exec(select(Item)).one()
    assert response.headers["location"] == f"/wardrobe/{item.id}"
    assert (item.piece_id, item.product_id) == (piece_id, product_id)
    assert item.photo.startswith("items/") and media_file(item.photo).exists()
    assert session.get(Product, product_id).tracked is False
    assert "Summer mirror selfie" in client.get(f"/wardrobe/{item.id}").text


def test_piece_crop_is_used_when_the_product_image_fails(client, session, look, monkeypatch):
    piece_id, _ = look
    fake_images(monkeypatch, ok=False)
    client.post("/wardrobe", data={"name": "Shorts", "category": "bottom", "piece_id": piece_id})
    item = session.exec(select(Item)).one()
    assert item.photo.startswith("items/") and media_file(item.photo).exists()


def test_look_shows_owned_pieces(client, session, look):
    piece_id, _ = look
    insp_id = session.get(InspirationPiece, piece_id).inspiration_id
    page = client.get(f"/inspirations/{insp_id}").text
    assert f"/wardrobe/new?piece_id={piece_id}" in page
    client.post("/wardrobe", data={"name": "My shorts", "category": "bottom", "piece_id": piece_id})
    page = client.get(f"/inspirations/{insp_id}").text
    assert "In your wardrobe:" in page and ">My shorts</a>" in page
    assert f"/wardrobe/new?piece_id={piece_id}" not in page


def test_plain_add_item_still_works(client, session):
    assert "Adding from" not in client.get("/wardrobe/new").text
    client.post("/wardrobe", data={"name": "Tee", "category": "top"})
    assert session.exec(select(Item)).one().photo is None
