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


def test_init_db_adds_new_columns_to_old_tables(tmp_path, monkeypatch):
    from sqlalchemy import inspect, text

    from wardrobe import db

    engine = db.get_engine()
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE item (id INTEGER PRIMARY KEY, name VARCHAR)"))
        connection.execute(text("INSERT INTO item (name) VALUES ('old tee')"))
    db.init_db()
    columns = {c["name"] for c in inspect(engine).get_columns("item")}
    assert {"times_worn", "category", "photo"} <= columns
    with engine.connect() as connection:
        assert connection.execute(text("SELECT times_worn FROM item")).scalar() == 0
