import io

from PIL import Image


def png_bytes(size=(40, 60), color=(200, 200, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


class FakeAI:
    """Stands in for wardrobe.ai.AI: returns canned answers and records calls."""

    def __init__(self, answer=None, error: Exception | None = None, reply: str = "ok"):
        self.answer, self.error, self.reply = answer, error, reply
        self.calls: list[dict] = []

    def extract(self, schema, instructions, images=(), system=None, effort="medium", tools=None):
        self.calls.append(
            {"schema": schema, "instructions": instructions, "images": images, "tools": tools}
        )
        if self.error:
            raise self.error
        return self.answer

    def chat(self, system, messages, effort="low"):
        self.calls.append({"system": system, "messages": messages})
        if self.error:
            raise self.error
        return self.reply
