import json
import subprocess
import threading
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from wardrobe import ai, claude_code, config
from wardrobe.ai import AIError, web_search_tool
from wardrobe.claude_code import ClaudeCodeAI


class Answer(BaseModel):
    colour: str
    count: int


LIMITS = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
    "five_hour": {"utilization": 0.28, "resetsAt": 1795276200},
    "seven_day": {"utilization": 0.36, "resetsAt": 1795392000}}}}  # fmt: skip


class FakeProcess:
    """Stands in for the `claude -p` process: streams the queued events as JSON lines."""

    def __init__(self, payload):
        self.killed = threading.Event()
        self.returncode = None
        if payload == "hang":
            self.lines = self.hang()
        else:
            result = payload
            if not isinstance(payload, str):
                result = json.dumps({"type": "result", **payload})
            self.lines = iter([json.dumps(LIMITS) + "\n", result + "\n"])
        self.stdout, self.stderr = self, SimpleNamespace(read=lambda: "")

    def hang(self):
        self.killed.wait(5)
        return
        yield

    def __iter__(self):
        return self.lines

    def kill(self):
        self.killed.set()
        self.returncode = -9

    def poll(self):
        return self.returncode

    def wait(self):
        self.returncode = self.returncode or 0


@pytest.fixture
def calls(monkeypatch):
    """Fake `claude -p`: records the command and replies with the queued payloads."""
    recorded, replies = [], []

    def popen(command, **kwargs):
        recorded.append(command)
        payload = replies.pop(0)
        if isinstance(payload, Exception):
            raise payload
        return FakeProcess(payload)

    monkeypatch.setattr(subprocess, "Popen", popen)
    return recorded, replies


def test_provider_is_selected_by_setting(monkeypatch):
    monkeypatch.setenv("WARDROBE_AI_PROVIDER", "claude-code")
    config.get_settings.cache_clear()
    assert ai.ai_enabled() and isinstance(ai.get_ai(), ClaudeCodeAI)


def test_extract_uses_schema_photos_and_only_read_only_tools(calls, tmp_path):
    recorded, replies = calls
    photo = tmp_path / "look.jpg"
    photo.write_bytes(b"x")
    replies.append({"type": "result", "is_error": False,
                    "structured_output": {"colour": "blue", "count": 3}})  # fmt: skip
    answer = ClaudeCodeAI().extract(Answer, "Describe it", images=[photo], system="Be precise")
    assert answer == Answer(colour="blue", count=3)
    command = recorded[0]
    assert command[:2] == ["claude", "-p"] and str(photo.resolve()) in command[2]
    assert json.loads(command[command.index("--json-schema") + 1])["required"] == [
        "colour",
        "count",
    ]
    assert command[command.index("--allowedTools") + 1] == "Read"
    assert "Bash" in command[command.index("--disallowedTools") + 1]
    assert command[command.index("--add-dir") + 1] == str(tmp_path.resolve())
    assert command[command.index("--append-system-prompt") + 1] == "Be precise"


def test_web_search_is_allowed_only_when_asked(calls):
    recorded, replies = calls
    replies.append({"is_error": False, "result": '```json\n{"colour": "red", "count": 1}\n```'})
    answer = ClaudeCodeAI().extract(Answer, "Find it", tools=[web_search_tool("PL")])
    assert answer.colour == "red"  # falls back to the JSON inside the text reply
    assert recorded[0][recorded[0].index("--allowedTools") + 1] == "Read,WebSearch,WebFetch"


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (FileNotFoundError(), "Claude Code not found"),
        ("hang", "took longer"),
        ("not json", "Claude Code failed"),
        ({"is_error": True, "result": "Not logged in"}, "Not logged in"),
        ({"is_error": False, "structured_output": {"colour": 1}}, "unexpected answer"),
    ],
)
def test_failures_become_ai_errors(calls, reply, message, monkeypatch):
    monkeypatch.setattr(claude_code, "TIMEOUT_SECONDS", 0.1)
    calls[1].append(reply)
    with pytest.raises(AIError, match=message):
        ClaudeCodeAI().extract(Answer, "x")


def test_a_used_up_plan_limit_is_its_own_error(calls):
    from wardrobe.ai import LimitReached

    calls[1].append({"is_error": True, "result": "You've hit your 5-hour limit · resets 9pm"})
    with pytest.raises(LimitReached):
        ClaudeCodeAI().extract(Answer, "x")


def test_chat_sends_the_transcript(calls):
    recorded, replies = calls
    replies.append({"is_error": False, "result": " Wear the green knit. "})
    reply = ClaudeCodeAI().chat("You are a stylist", [{"role": "user", "content": "What now?"}])
    assert reply == "Wear the green knit."
    assert "USER: What now?" in recorded[0][2]
    assert recorded[0][recorded[0].index("--allowedTools") + 1] == ""
    assert claude_code.TIMEOUT_SECONDS >= 600


def test_subscription_limits_are_recorded(calls):
    from wardrobe import limits

    calls[1].append({"is_error": False, "structured_output": {"colour": "blue", "count": 3}})
    ClaudeCodeAI().extract(Answer, "x")
    assert limits.latest()["five_hour"] == 0.28 and limits.latest()["seven_day"] == 0.36
    entry = json.loads((config.get_settings().data_dir / "ai-usage.jsonl").read_text())
    assert entry["five_hour_end"] == 0.28


def test_cancelling_the_job_stops_the_running_call(calls):
    from wardrobe import jobs
    from wardrobe.ai import SearchCancelled

    calls[1].append("hang")
    job = jobs.start("search", "Tank top", "/x")
    errors = []

    def search():
        try:
            jobs.CURRENT_JOB.set(job.id)
            ClaudeCodeAI().extract(Answer, "x")
        except SearchCancelled as exc:
            errors.append(exc)

    worker = threading.Thread(target=search)
    worker.start()
    while not job.processes:
        threading.Event().wait(0.01)
    assert jobs.cancel(job.id)
    worker.join(2)
    assert errors and not worker.is_alive()
