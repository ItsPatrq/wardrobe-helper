def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_home_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Wardrobe Helper" in response.text


def test_redirect_stays_on_site():
    from wardrobe.web import redirect

    for target in ("https://evil.example", "//evil.example", "/\\evil.example"):
        assert redirect(target).headers["location"] == "/"
    assert redirect("/shopping", "oops").headers["location"] == "/shopping?error=oops"
