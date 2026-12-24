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


def test_init_db_adds_new_columns_to_old_tables():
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


def test_cli_import_inspirations(tmp_path, capsys, session):
    from tests.helpers import png_bytes
    from wardrobe.cli import main
    from wardrobe.models import Inspiration

    photo = tmp_path / "look.png"
    photo.write_bytes(png_bytes((100, 200)))
    main(["import-inspirations", str(photo), "--source", "instagram", "--analyze"])
    out = capsys.readouterr().out
    assert "AI is not configured" in out
    assert "Added look.png as inspiration #1 — saved" in out
    session.expire_all()
    assert session.get(Inspiration, 1).source == "instagram"


def test_dashboard_counts(client, session):
    from wardrobe.models import Category, Item

    session.add(Item(name="Unworn shirt", category=Category.TOP))
    session.commit()
    page = client.get("/").text
    assert "Outfits from your 1 item<" in page and "Start here" in page


def test_enum_column_defaults_use_member_names():
    """SQLAlchemy stores enum members by name, so added columns must default to names."""
    from wardrobe.db import sql_default
    from wardrobe.models import LookStatus, Match

    assert sql_default(Match.SIMILAR) == " DEFAULT 'SIMILAR'"
    assert sql_default(LookStatus.IDLE) == " DEFAULT 'IDLE'"
    assert sql_default("it's") == " DEFAULT 'it''s'"


def test_stylesheet_url_changes_with_the_file(client):
    from wardrobe.web import asset_version

    assert f"style.css?v={asset_version()}" in client.get("/wardrobe").text
