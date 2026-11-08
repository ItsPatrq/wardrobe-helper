"""Thin wrapper around the Anthropic API used by every AI-assisted feature.

Features call ``get_ai()``; it returns ``None`` when AI is disabled so callers can
fall back to manual / rule-based behaviour. Tests replace ``get_ai`` with a fake.
"""

import base64
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel

from wardrobe.config import get_settings

Effort = Literal["low", "medium", "high"]
# Server-side fallback: if the model declines, the API retries on a recommended model.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(RuntimeError):
    """The AI provider could not produce a usable answer."""


def image_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


class AI:
    def __init__(self, client: anthropic.Anthropic, model: str):
        self.client = client
        self.model = model

    def extract[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        images: Sequence[Path] = (),
        system: str | None = None,
        effort: Effort = "medium",
    ) -> T:
        """Ask for a structured answer validated against ``schema``."""
        content = [*(image_block(p) for p in images), {"type": "text", "text": instructions}]
        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system or anthropic.omit,
                messages=[{"role": "user", "content": content}],
                output_format=schema,
                output_config={"effort": effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIError as exc:
            raise AIError(f"AI request failed: {exc}") from exc
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise AIError(f"AI returned no usable answer (stop reason: {response.stop_reason})")
        return response.parsed_output

    def chat(self, system: str, messages: list[dict], effort: Effort = "low") -> str:
        """Plain conversational reply."""
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=messages,
                output_config={"effort": effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIError as exc:
            raise AIError(f"AI request failed: {exc}") from exc
        if response.stop_reason == "refusal":
            raise AIError("The AI declined to answer this request.")
        return "".join(block.text for block in response.content if block.type == "text")


def get_ai() -> AI | None:
    settings = get_settings()
    if settings.ai_provider != "anthropic":
        return None
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key or None)
    return AI(client, settings.ai_model)
