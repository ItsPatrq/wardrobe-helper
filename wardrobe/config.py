"""Application settings.

Everything personal (country, currency, API keys, data location) is read from
environment variables or a local, git-ignored ``.env`` file, so the repository
stays generic while each machine carries its own configuration.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WARDROBE_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Storage
    data_dir: Path = Path("data")

    # Locale — drives shop selection, currency and listing language.
    country: str = "US"  # ISO 3166-1 alpha-2
    currency: str = "USD"  # ISO 4217
    language: str = "en"  # language for generated listings / search terms
    shops_file: Path | None = None  # optional JSON with extra/replacement shops

    # Owner profile (used by the stylist for sizing and fit advice)
    owner_name: str = ""
    owner_sizes: str = ""  # free text, e.g. "tops M, waist 32, EU 41 shoes"
    owner_style_notes: str = ""

    # "none" keeps the app fully offline with rule-based fallbacks only.
    # "anthropic": API key, billed per request. "claude-code": your Claude subscription
    # through the locally installed, logged-in Claude Code CLI (see wardrobe.claude_code).
    ai_provider: Literal["anthropic", "claude-code", "none"] = "none"
    claude_code_path: str = "claude"
    claude_code_model: str = ""  # empty = Claude Code's default model
    # Model for quick product searches (thorough searches use the default model); empty
    # picks Sonnet for the provider in use.
    quick_search_model: str = ""
    whisper_model: str = "small"  # faster-whisper model for video transcripts
    search_mode: Literal["quick", "thorough"] = "quick"  # for searches started automatically
    ai_model: str = "claude-opus-5-5"
    anthropic_api_key: str | None = None
    # After a look is broken down, search shops for every piece automatically.
    auto_shop: bool = True
    # While the web app runs, re-check tracked prices when the last check is older than
    # this many hours (new sales show up as deals); 0 switches automatic checks off.
    price_check_hours: float = 12
    # Extra or corrected round exchange rates (value of one unit in PLN), see wardrobe.fx.
    fx_rates: dict[str, float] = {}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "wardrobe.sqlite3"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"


@lru_cache
def get_settings() -> Settings:
    return Settings()
