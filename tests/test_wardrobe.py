import io

from PIL import Image

from wardrobe.models import Item
from wardrobe.storage import thumb_of


def png_bytes(size=(40, 60), color=(200, 200, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def create(client, **fields):
    data = {"name": "White tee", "category": "top", "color": "white", **fields}
    return client.post("/wardrobe", data=data, follow_redirects=False)


def test_create_item_with_photo(client, session):
    response = client.post(
        "/wardrobe",
        data={"name": "Samba sneakers", "category": "shoes", "purchase_price": "", "tags": "a, b"},
        files={"photo": ("s.png", png_bytes(), "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    item = session.get(Item, int(response.headers["location"].rsplit("/", 1)[1]))
    assert item.category == "shoes"
    assert item.purchase_price is None
    assert item.tag_list == ["a", "b"]
    assert item.photo.endswith(".jpg")
    assert client.get(f"/media/{item.photo}").status_code == 200
    assert client.get(f"/media/{thumb_of(item.photo)}").status_code == 200


def test_rejects_non_image_upload(client):
    response = client.post(
        "/wardrobe",
        data={"name": "x"},
        files={"photo": ("x.png", b"not an image", "image/png")},
    )
    assert response.status_code == 400


def test_list_filters(client):
    create(client, name="Grey sweatpants", category="bottom", color="grey")
    create(client, name="White tee")
    create(client, name="Old jeans", category="bottom", status="sold")

    page = client.get("/wardrobe").text
    assert "Grey sweatpants" in page and "White tee" in page and "Old jeans" not in page

    page = client.get("/wardrobe", params={"category": "bottom", "status": ""}).text
    assert "Grey sweatpants" in page and "Old jeans" in page and "White tee" not in page

    page = client.get("/wardrobe", params={"q": "grey"}).text
    assert "Grey sweatpants" in page and "White tee" not in page


def test_edit_worn_and_delete(client, session):
    location = create(client).headers["location"]
    item_id = int(location.rsplit("/", 1)[1])

    client.post(location, data={"name": "Cream tee", "category": "top", "purchase_price": "49.99"})
    client.post(f"{location}/worn")
    item = session.get(Item, item_id)
    session.refresh(item)
    assert (item.name, item.purchase_price, item.times_worn) == ("Cream tee", 49.99, 1)
    assert "Cream tee" in client.get(location).text
    assert client.get(f"{location}/edit").status_code == 200

    client.post(f"{location}/delete")
    assert client.get(location).status_code == 404


def test_new_form_renders(client):
    assert 'name="category"' in client.get("/wardrobe/new").text
