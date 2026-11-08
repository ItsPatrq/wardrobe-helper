"""AI feedback on photos of the owner wearing outfits."""

from pydantic import BaseModel

from wardrobe.ai import AI
from wardrobe.catalogue import owner_block, wardrobe_block
from wardrobe.models import LookPhoto
from wardrobe.storage import media_file


class LookFeedback(BaseModel):
    verdict: str
    works: list[str]
    improve: list[str]


def feedback(look: LookPhoto, ai: AI) -> str:
    """Honest, constructive styling feedback on the photo, as display text."""
    prompt = (
        f"{owner_block()}\n\nItems worn:\n{wardrobe_block(look.items)}\n\n"
        f"<owner_notes>{look.notes}</owner_notes>\n\n"
        "This is a photo of the owner wearing an outfit. Give honest, kind, specific "
        "feedback on fit, proportions and colours, and concrete improvements (including "
        "swaps from their wardrobe if any listed items would work better)."
    )
    result = ai.extract(
        LookFeedback,
        prompt,
        images=[media_file(look.photo)],
        system="You are a supportive menswear stylist.",
        effort="low",
    )
    lines = [result.verdict, "", "What works:", *(f"• {w}" for w in result.works)]
    lines += ["", "To improve:", *(f"• {i}" for i in result.improve)]
    return "\n".join(lines)
