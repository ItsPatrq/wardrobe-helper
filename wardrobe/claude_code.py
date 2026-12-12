"""Run the app's AI features on a Claude subscription through the Claude Code CLI.

``WARDROBE_AI_PROVIDER=claude-code`` makes every AI feature call ``claude -p`` (the
non-interactive mode of Claude Code) instead of the Anthropic API, so usage counts
against the owner's Claude Pro/Max plan rather than being billed per request. Claude
Code must be installed and logged in on the machine running the app.

Answers are constrained with ``--json-schema`` and validated against the same pydantic
models as the API path. Only read-only tools are allowed: ``Read`` (for the photos) and,
when a feature asks for web search, ``WebSearch``/``WebFetch``.
"""

import json
import re
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from wardrobe import jobs
from wardrobe.ai import AIError, LimitReached, SearchCancelled
from wardrobe.config import get_settings
from wardrobe.limits import WINDOWS
from wardrobe.limits import record as record_limits

CURRENT_LABEL: ContextVar[str] = ContextVar("ai_usage_label", default="")  # e.g. "piece 44"

Effort = Literal["low", "medium", "high"]
TIMEOUT_SECONDS = 900  # a multi-shop search can take several minutes
WEB_TOOLS = ["WebSearch", "WebFetch"]


LIMIT_HIT = re.compile(r"hit your .*limit", re.IGNORECASE)


class ClaudeCodeError(AIError):
    """Shown to the owner like any other AI failure."""


def _uses_web_search(tools: list[dict] | None) -> bool:
    return any(tool.get("name") == "web_search" for tool in tools or [])


class ClaudeCodeAI:
    """Same interface as ``wardrobe.ai.AI``: ``extract`` and ``chat``."""

    def __init__(self, executable: str = "claude", model: str = ""):
        self.executable = executable
        self.model = model

    def _run(
        self,
        prompt: str,
        system: str | None,
        tools: list[str],
        extra_dirs: Sequence[Path] = (),
        schema: dict | None = None,
        effort: Effort | None = None,
        model: str | None = None,
    ) -> dict:
        command = [
            self.executable, "-p", prompt,
            "--output-format", "stream-json", "--verbose",
            "--no-session-persistence",
            "--strict-mcp-config",  # no MCP servers from the owner's settings
            "--setting-sources", "",  # ignore project/user settings, hooks and memory
            "--allowedTools", ",".join(tools),
            "--disallowedTools", "Bash,Edit,Write,NotebookEdit,Task",
        ]  # fmt: skip
        if system:
            command += ["--append-system-prompt", system]
        if schema is not None:
            command += ["--json-schema", json.dumps(schema)]
        for directory in extra_dirs:
            command += ["--add-dir", str(directory)]
        if model or self.model:
            command += ["--model", model or self.model]
        if effort:
            command += ["--effort", effort]
        started = time.monotonic()
        result, limits = self._stream(command)
        log_usage(result, time.monotonic() - started, limits)
        if result.get("is_error"):
            message = f"Claude Code error: {str(result.get('result'))[:300]}"
            if LIMIT_HIT.search(message):
                raise LimitReached(message)
            raise ClaudeCodeError(message)
        return result

    def _stream(self, command: list[str]) -> tuple[dict, list[dict]]:
        """Run Claude Code, reading its event stream; return the result and limit readings.

        The process is registered with the current job, so cancelling the job kills it.
        """
        if jobs.cancelled():
            raise SearchCancelled()
        try:
            process = subprocess.Popen(  # noqa: S603 - fixed executable, no shell
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                cwd=get_settings().data_dir,
            )
        except FileNotFoundError as exc:
            raise ClaudeCodeError(
                f"Claude Code not found ('{self.executable}'). Install it and run `claude` "
                "once to log in, or set WARDROBE_CLAUDE_CODE_PATH."
            ) from exc
        jobs.register(process)
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            process.kill()

        timer = threading.Timer(TIMEOUT_SECONDS, stop)
        timer.start()
        result: dict = {}
        readings: list[dict] = []
        tool_calls: Counter[str] = Counter()
        try:
            for line in process.stdout or ():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "rate_limit_event":
                    info = event.get("rate_limit_info") or {}
                    record_limits(info)
                    readings.append(info.get("unifiedWindows") or {})
                elif event.get("type") == "assistant":
                    for block in (event.get("message") or {}).get("content") or []:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            tool_calls[block.get("name", "?")] += 1
                elif event.get("type") == "result":
                    result = event | {"tool_calls": dict(tool_calls)}
            stderr = process.stderr.read() if process.stderr else ""
            process.wait()
        finally:
            timer.cancel()
            jobs.unregister(process)
        if jobs.cancelled():
            raise SearchCancelled()
        if not result:
            if timed_out.is_set():
                raise ClaudeCodeError(f"Claude Code took longer than {TIMEOUT_SECONDS}s")
            detail = stderr.strip()[:300]
            raise ClaudeCodeError(f"Claude Code failed: {detail or 'no output'}")
        return result, readings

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
        allowed = ["Read"] + (WEB_TOOLS if _uses_web_search(tools) else [])
        photos = [Path(p).resolve() for p in images]
        prompt = instructions
        if photos:
            listing = "\n".join(f"- {p}" for p in photos)
            prompt = f"Look at these photos first (use the Read tool):\n{listing}\n\n{instructions}"
        result = self._run(
            prompt,
            system,
            allowed,
            extra_dirs=sorted({p.parent for p in photos}),
            schema=schema.model_json_schema(),
            effort=effort,
            model=model,
        )
        answer = result.get("structured_output")
        try:
            if answer is not None:
                return schema.model_validate(answer)
            return schema.model_validate_json(_json_text(str(result.get("result", ""))))
        except ValidationError as exc:
            raise ClaudeCodeError(f"Claude Code returned an unexpected answer: {exc}") from exc

    def chat(self, system: str, messages: list[dict], effort: Effort = "low") -> str:
        transcript = "\n\n".join(
            f"{m['role'].upper()}: {m['content'] if isinstance(m['content'], str) else ''}"
            for m in messages
        )
        prompt = f"Conversation so far:\n\n{transcript}\n\nWrite the assistant's next reply only."
        return str(self._run(prompt, system, [], effort=effort).get("result", "")).strip()


USAGE_LOG = "ai-usage.jsonl"


def limit_change(readings: list[dict]) -> dict[str, float]:
    """Utilisation at the first and last request of a call, per window."""
    change = {}
    for name in WINDOWS:
        values = [
            r[name]["utilization"]
            for r in readings
            if r.get(name, {}).get("utilization") is not None
        ]
        if values:
            change[f"{name}_start"], change[f"{name}_end"] = values[0], values[-1]
    return change


def log_usage(result: dict, seconds: float, readings: list[dict] = ()) -> None:
    """Append what a call used (tokens, API-equivalent cost, time) to data/ai-usage.jsonl.

    On a subscription nothing is billed per call; the cost is what the same call would
    cost on the API, a fair measure of how much of the plan's usage limit it takes.
    """
    usage = result.get("usage") or {}
    entry = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seconds": round(seconds, 1),
        "cost_usd": result.get("total_cost_usd"),
        "turns": result.get("num_turns"),
        "input_tokens": usage.get("input_tokens"),
        "cache_read_tokens": usage.get("cache_read_input_tokens"),
        "cache_write_tokens": usage.get("cache_creation_input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "tool_calls": result.get("tool_calls") or {},
        "models": sorted((result.get("modelUsage") or {}).keys()),
        "error": bool(result.get("is_error")),
        "label": CURRENT_LABEL.get(),
        **limit_change(list(readings)),
    }
    try:
        get_settings().data_dir.mkdir(parents=True, exist_ok=True)
        with (get_settings().data_dir / USAGE_LOG).open("a") as log:
            log.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # usage stats must never break a feature


def usage_by_label(only: str = "") -> dict[str, dict]:
    """Per label: API-equivalent cost (USD), AI seconds, and percentage points of the 5-hour
    and weekly limits used (None when Claude Code did not report them).

    ``only`` limits the totals to one label (lines without it are not even parsed)."""
    totals: dict[str, dict] = {}
    try:
        lines = (get_settings().data_dir / USAGE_LOG).read_text().splitlines()
    except OSError:
        return totals
    for line in lines:
        if only not in line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        label = entry.get("label")
        if not label or (only and label != only):
            continue
        total = totals.setdefault(label, {"cost": 0.0, "seconds": 0.0, "windows": {}})
        total["cost"] += entry.get("cost_usd") or 0
        total["seconds"] += entry.get("seconds") or 0
        for name in WINDOWS:
            start, end = entry.get(f"{name}_start"), entry.get(f"{name}_end")
            if start is not None and end is not None:
                low, high = total["windows"].get(name, (start, end))
                total["windows"][name] = (min(low, start), max(high, end))
    for total in totals.values():
        windows = total.pop("windows")
        for name in WINDOWS:
            low_high = windows.get(name)
            total[name] = round((low_high[1] - low_high[0]) * 100, 1) if low_high else None
    return totals


def look_label(inspiration_id: int) -> str:
    return f"look {inspiration_id}"


def _json_text(text: str) -> str:
    """The JSON object inside a reply that may be wrapped in a code fence."""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text
