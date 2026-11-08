def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_home_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Wardrobe Helper" in response.text
