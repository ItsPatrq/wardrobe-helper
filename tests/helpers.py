import io

from PIL import Image

from wardrobe.photo_check import PhotoCheck


def png_bytes(size=(40, 60), color=(200, 200, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


class FakeAI:
    """Stands in for wardrobe.ai.AI: returns canned answers and records calls.

    ``answer`` is returned for every ``extract`` call, or looked up by schema when it
    is a ``{schema: answer}`` dict; a callable answer is called with the instructions.
    """

    def __init__(self, answer=None, error: Exception | None = None, reply: str = "ok"):
        self.answer, self.error, self.reply = answer, error, reply
        self.calls: list[dict] = []

    def extract(
        self, schema, instructions, images=(), system=None, effort="medium", tools=None, model=None
    ):
        self.calls.append(
            {"schema": schema, "instructions": instructions, "images": images, "tools": tools,
             "effort": effort, "model": model}
        )  # fmt: skip
        if self.error:
            raise self.error
        answer = self.answer
        if schema is PhotoCheck and not (isinstance(answer, dict) and schema in answer):
            return PhotoCheck(verdicts=[])  # unless a test says otherwise, keep every offer
        if isinstance(answer, dict):  # different answers per output schema
            answer = answer[schema]
        return answer(instructions) if callable(answer) else answer

    @property
    def searches(self) -> list[dict]:
        """Calls other than photo checks of found offers."""
        return [call for call in self.calls if call.get("schema") is not PhotoCheck]

    def chat(self, system, messages, effort="low"):
        self.calls.append({"system": system, "messages": messages})
        if self.error:
            raise self.error
        return self.reply
