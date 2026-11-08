import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from wardrobe import config, db


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Point every test at a throwaway data directory with AI disabled."""
    monkeypatch.setenv("WARDROBE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "none")
    monkeypatch.delenv("WARDROBE_ANTHROPIC_API_KEY", raising=False)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    yield
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()


@pytest.fixture
def client():
    from wardrobe.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def session(client):
    with Session(db.get_engine()) as s:
        yield s
