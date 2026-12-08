"""Running AI searches: what is in progress, and cancelling it.

Every look breakdown and product search runs as a ``Job``. The Claude Code processes a
job starts are registered with it, so cancelling a job stops them at once (a search
started by accident costs nothing more). Jobs live in memory: the list shows what this
app process is doing now and what it finished recently.
"""

import contextvars
import itertools
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

CURRENT_JOB: contextvars.ContextVar[int | None] = contextvars.ContextVar("job", default=None)
KEEP_FINISHED = 30


@dataclass
class Job:
    id: int
    kind: str  # "look", "search", "lookalikes", "thorough search"
    title: str
    href: str  # the page that shows the job's result
    inspiration_id: int | None = None
    piece_id: int | None = None
    stage: str = "waiting"
    started: float = field(default_factory=time.time)
    finished: float | None = None
    cancelled: bool = False
    error: str = ""
    limits_at_start: dict[str, float] = field(default_factory=dict)
    processes: list[subprocess.Popen] = field(default_factory=list, repr=False)

    @property
    def active(self) -> bool:
        return self.finished is None

    @property
    def seconds(self) -> int:
        return int((self.finished or time.time()) - self.started)


_lock = threading.Lock()
_ids = itertools.count(1)
_jobs: dict[int, Job] = {}


def start(kind: str, title: str, href: str, **links) -> Job:
    from wardrobe.limits import latest

    job = Job(next(_ids), kind, title, href, limits_at_start=latest(), **links)
    with _lock:
        _jobs[job.id] = job
        finished = sorted((j for j in _jobs.values() if not j.active), key=lambda j: j.finished)
        for old in finished[:-KEEP_FINISHED]:
            del _jobs[old.id]
    return job


def finish(job: Job, error: str = "") -> None:
    job.finished = time.time()
    job.error = "" if job.cancelled else error
    job.stage = "cancelled" if job.cancelled else ("failed" if error else "done")


def get(job_id: int) -> Job | None:
    return _jobs.get(job_id)


def all_jobs() -> list[Job]:
    with _lock:
        return sorted(_jobs.values(), key=lambda j: (not j.active, -j.started))


def active_for(*, inspiration_id: int | None = None, piece_id: int | None = None) -> list[Job]:
    return [
        j
        for j in all_jobs()
        if j.active
        and (inspiration_id is None or j.inspiration_id == inspiration_id)
        and (piece_id is None or j.piece_id == piece_id)
    ]


def cancel(job_id: int) -> bool:
    """Stop the job's running AI calls; it then ends as "cancelled"."""
    job = _jobs.get(job_id)
    if job is None or not job.active:
        return False
    job.cancelled = True
    for process in list(job.processes):
        if process.poll() is None:
            process.kill()
    return True


def cancelled() -> bool:
    """Whether the job this thread works for was cancelled."""
    job = _jobs.get(CURRENT_JOB.get() or 0)
    return bool(job and job.cancelled)


def register(process: subprocess.Popen) -> None:
    """Attach a started AI process to the current job (so cancelling can stop it)."""
    if job := _jobs.get(CURRENT_JOB.get() or 0):
        job.processes.append(process)
        if job.cancelled:
            process.kill()


def unregister(process: subprocess.Popen) -> None:
    job = _jobs.get(CURRENT_JOB.get() or 0)
    if job and process in job.processes:
        job.processes.remove(process)


def run_as(job: Job, function: Callable[[], object]) -> None:
    """Run ``function`` as this job: its AI calls are attributed to it and cancellable."""
    from wardrobe.claude_code import CURRENT_LABEL

    CURRENT_JOB.set(job.id)
    if job.inspiration_id is not None:
        CURRENT_LABEL.set(f"look {job.inspiration_id}")
    try:
        function()
    except Exception as exc:  # recorded on the job; the caller's own handling already ran
        finish(job, str(exc)[:300])
        raise
    finish(job, job.error)


def in_context[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Run ``function`` in worker threads with the caller's job and usage label."""
    context = contextvars.copy_context()

    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        return context.copy().run(function, *args, **kwargs)

    return run
