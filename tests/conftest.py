import pytest
from fastapi.testclient import TestClient

from wardrobe import config, db

CACHED_GETTERS = (config.get_settings, db.get_engine)


def clear_caches() -> None:
    if db.get_engine.cache_info().currsize:
        db.get_engine().dispose()
    for getter in CACHED_GETTERS:
        getter.cache_clear()


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Point every test at a throwaway data directory with AI disabled."""
    monkeypatch.setenv("WARDROBE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "none")
    monkeypatch.delenv("WARDROBE_ANTHROPIC_API_KEY", raising=False)
    clear_caches()
    yield
    clear_caches()


@pytest.fixture
def client():
    from wardrobe.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def session(client):
    yield from db.get_session()
