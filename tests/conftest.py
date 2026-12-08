import httpx
import pytest
from fastapi.testclient import TestClient

from wardrobe import config, db, jobs, limits, profile

CACHED_GETTERS = (config.get_settings, db.get_engine, profile.owner_gender)


def clear_caches() -> None:
    if db.get_engine.cache_info().currsize:
        db.get_engine().dispose()
    for getter in CACHED_GETTERS:
        getter.cache_clear()
    limits._latest.clear()
    jobs._jobs.clear()


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Point every test at a throwaway data directory with AI disabled."""
    monkeypatch.setenv("WARDROBE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "none")
    monkeypatch.setenv("WARDROBE_PRICE_CHECK_HOURS", "0")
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


@pytest.fixture
def ai_on(monkeypatch):
    """AI provider switched on, prices in PLN (tests then replace ``get_ai`` with a fake)."""
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("WARDROBE_CURRENCY", "PLN")
    config.get_settings.cache_clear()


@pytest.fixture(autouse=True)
def shops_offline(monkeypatch):
    """No test reaches real shops: price checks get "blocked" unless a test fakes a shop."""
    from wardrobe import pricing

    blocked = httpx.MockTransport(lambda request: httpx.Response(403))
    monkeypatch.setattr(pricing, "http_client", lambda *args: httpx.Client(transport=blocked))
