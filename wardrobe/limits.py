"""The Claude subscription's usage limits, as Claude Code reports them.

Every Claude Code request reports how much of the plan's 5-hour and weekly (7-day)
limits is used. The app keeps the latest numbers (in memory and in data/limits.json, so
they survive a restart) to show them in the header and on the searches page, and to say
how much of each limit a look's search took.
"""

import json
import threading
import time
from contextlib import suppress

from wardrobe.config import get_settings

LIMITS_FILE = "limits.json"
WINDOWS = ("five_hour", "seven_day")

_lock = threading.Lock()
_latest: dict[str, float] = {}


def record(rate_limit_info: dict) -> None:
    """Store the utilisation from a Claude Code ``rate_limit_event``."""
    windows = rate_limit_info.get("unifiedWindows") or {}
    update: dict[str, float] = {}
    for name in WINDOWS:
        window = windows.get(name) or {}
        if window.get("utilization") is not None:
            update[name] = float(window["utilization"])
            update[f"{name}_resets"] = float(window.get("resetsAt") or 0)
    if not update:
        return
    update["at"] = time.time()
    with _lock:
        _latest.update(update)
        try:
            get_settings().data_dir.mkdir(parents=True, exist_ok=True)
            (get_settings().data_dir / LIMITS_FILE).write_text(json.dumps(_latest))
        except OSError:
            pass


def latest() -> dict[str, float]:
    """Latest known utilisation (0–1) per window, with reset times; {} if never seen."""
    with _lock:
        if not _latest:
            with suppress(OSError, ValueError):
                _latest.update(json.loads((get_settings().data_dir / LIMITS_FILE).read_text()))
        return dict(_latest)


def used_since(start: dict[str, float]) -> dict[str, float]:
    """Percentage points of each limit used since ``start`` (a window reset counts from 0)."""
    now = latest()
    used = {}
    for name in WINDOWS:
        if name not in now:
            continue
        before = start.get(name, now[name])
        if now.get(f"{name}_resets", 0) != start.get(f"{name}_resets", 0):
            before = 0.0  # the window was reset in between
        used[name] = max(0.0, now[name] - before) * 100
    return used


def reset_in(name: str) -> str:
    """When a window resets, e.g. "2 h 10 min" ("" when unknown)."""
    resets = latest().get(f"{name}_resets")
    if not resets:
        return ""
    minutes = max(0, int((resets - time.time()) / 60))
    if minutes >= 24 * 60:
        return f"{minutes // (24 * 60)} d {minutes % (24 * 60) // 60} h"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"
