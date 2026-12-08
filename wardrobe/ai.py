"""Thin wrapper around the Anthropic API used by every AI-assisted feature.

Features call ``get_ai()``; it returns ``None`` when AI is disabled so callers can
fall back to manual / rule-based behaviour. Tests replace ``get_ai`` with a fake.
"""

import base64
import mimetypes
from collections.abc import Callable, Sequence
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import anthropic
from pydantic import BaseModel

from wardrobe.config import get_settings

if TYPE_CHECKING:
    from wardrobe.claude_code import ClaudeCodeAI

Effort = Literal["low", "medium", "high"]
# Server-side fallback: if the model declines, the API retries on a recommended model.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
TIMEOUT_SECONDS = 300


MISSING_CREDENTIALS = (
    "No Anthropic credentials found: set WARDROBE_ANTHROPIC_API_KEY (or ANTHROPIC_API_KEY)."
)


class AIError(RuntimeError):
    """The AI provider could not produce a usable answer."""


class LimitReached(AIError):
    """The Claude plan's usage limit is used up; searches cut off by it are incomplete."""


class SearchCancelled(AIError):
    """The owner cancelled the search."""

    def __init__(self, message: str = "Cancelled"):
        super().__init__(message)


def image_block(path: Path) -> dict:
    media_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}


class AI:
    def __init__(self, client: anthropic.Anthropic, model: str):
        self.client = client
        self.model = model

    def _send(
        self,
        method,
        effort: Effort,
        system: str | None,
        messages: list,
        model: str | None = None,
        **kwargs,
    ):
        """Call a ``beta.messages`` method with shared options and error handling."""
        try:
            response = method(
                model=model or self.model,
                max_tokens=16000,
                system=system or anthropic.omit,
                messages=messages,
                output_config={"effort": effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
                **kwargs,
            )
        except anthropic.APIError as exc:
            raise AIError(f"AI request failed: {exc}") from exc
        except anthropic.CredentialsError as exc:  # broken profile / credentials file
            raise AIError(f"{MISSING_CREDENTIALS} ({exc})") from exc
        except TypeError as exc:
            # With nothing configured the SDK raises a bare TypeError; no specific class exists.
            if "authentication" not in str(exc):
                raise
            raise AIError(MISSING_CREDENTIALS) from exc
        if response.stop_reason == "refusal":
            raise AIError("The AI declined to answer this request.")
        return response

    def extract[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        images: Sequence[Path] = (),
        system: str | None = None,
        effort: Effort = "medium",
        tools: list[dict] | None = None,
        model: str | None = None,
    ) -> T:
        """Ask for a structured answer validated against ``schema``.

        ``tools`` may hold server tools (e.g. web search) the model can use first;
        ``model`` overrides the configured model (e.g. a cheaper one for quick searches).
        """
        content = [*(image_block(p) for p in images), {"type": "text", "text": instructions}]
        response = self._send(
            self.client.beta.messages.parse,
            effort,
            system,
            [{"role": "user", "content": content}],
            model=model,
            output_format=schema,
            tools=tools or anthropic.omit,
        )
        if response.parsed_output is None:
            raise AIError(f"AI returned no usable answer (stop reason: {response.stop_reason})")
        return response.parsed_output

    def chat(self, system: str, messages: list[dict], effort: Effort = "low") -> str:
        """Plain conversational reply (used by the stylist)."""
        response = self._send(
            self.client.beta.messages.create,
            effort,
            system,
            messages,
            cache_control={"type": "ephemeral"},  # the large context repeats every turn
        )
        return "".join(block.text for block in response.content if block.type == "text")


NOT_CONFIGURED = (
    "AI is not configured (set WARDROBE_AI_PROVIDER=claude-code to use your Claude "
    "subscription, or anthropic with an API key)."
)


def run_ai[T](task: Callable[[AI], T]) -> tuple[T | None, str]:
    """Run an AI-backed task. Returns ``(result, "")`` or ``(None, message to show)``."""
    ai = get_ai()
    if ai is None:
        return None, NOT_CONFIGURED
    try:
        return task(ai), ""
    except AIError as exc:
        return None, str(exc)


def ai_enabled() -> bool:
    return get_settings().ai_provider in ("anthropic", "claude-code")


@cache
def _client(api_key: str | None) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_SECONDS)


def get_ai() -> "AI | ClaudeCodeAI | None":
    if not ai_enabled():
        return None
    settings = get_settings()
    if settings.ai_provider == "claude-code":
        from wardrobe.claude_code import ClaudeCodeAI

        return ClaudeCodeAI(settings.claude_code_path, settings.claude_code_model)
    return AI(_client(settings.anthropic_api_key or None), settings.ai_model)


def web_search_tool(country: str) -> dict:
    """Anthropic's server-side web search, localised to the owner's country."""
    return {
        "type": "web_search_20260209",
        "name": "web_search",
        "max_uses": 5,
        "user_location": {"type": "approximate", "country": country.upper()},
    }
