"""Running AI searches: what is in progress, and cancelling it.

Every look breakdown and product search runs as a ``Job``. The Claude Code processes a
job starts are registered with it, so cancelling a job stops them at once (a search
started by accident costs nothing more).

Jobs are also written to the database (``JobRecord``), so every app process sees the
others' work: a search started from the CLI or a script shows up in the web app, and
cancelling it there asks that process to stop (it checks every few seconds). A job's
id is its record's id, unique across processes.
"""

import contextvars
import itertools
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import median

logger = logging.getLogger(__name__)

CURRENT_JOB: contextvars.ContextVar[int | None] = contextvars.ContextVar("job", default=None)
KEEP_FINISHED = 30
CANCEL_POLL_SECONDS = 3  # how often a job asks the database whether it was cancelled
STAGE_SAVE_SECONDS = 2  # stage changes reach the database at most this often


@dataclass
class Job:
    id: int
    kind: str  # "look", "search (quick)", "lookalikes (thorough)"…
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
    external: bool = False  # run by another app process (seen through the database)
    used_five_hour: float | None = None  # % of the 5-hour limit used (finished jobs)
    begun: bool = False  # its work started (a queued job waits for its turn)
    # What a search of one piece changed (see wardrobe.results).
    best_before: int | None = None
    best_after: int | None = None
    price_before: float | None = None
    price_after: float | None = None
    shop_after: str = ""
    kept_pick: bool = False
    new_offers: int | None = None
    _checked: float = field(default=0.0, repr=False)  # last cancel check in the database
    _saved: float = field(default=0.0, repr=False)  # last stage save

    @property
    def active(self) -> bool:
        return self.finished is None

    @property
    def seconds(self) -> int:
        return int((self.finished or time.time()) - self.started)

    @property
    def paused(self) -> bool:
        return self.stage.startswith("paused")


RESULT = (
    "best_before", "best_after", "price_before", "price_after", "shop_after", "kept_pick",
    "new_offers",
)  # fmt: skip

_lock = threading.Lock()
_fallback_ids = itertools.count(-1, -1)  # when the database is unavailable (never collide)
_jobs: dict[int, Job] = {}


def _engine():
    from wardrobe.db import get_engine

    return get_engine()


def _save(job: Job, **extra) -> int | None:
    """Write the job to its database record (creating it); its id, None on failure."""
    from sqlmodel import Session

    from wardrobe.models import JobRecord

    try:
        with Session(_engine()) as session:
            record = session.get(JobRecord, job.id) if job.id > 0 else None
            if record is None:
                record = JobRecord(pid=os.getpid())
            record.kind, record.title, record.href = job.kind, job.title, job.href
            record.inspiration_id, record.piece_id = job.inspiration_id, job.piece_id
            record.stage, record.started, record.finished = job.stage, job.started, job.finished
            record.error = job.error
            for name in RESULT:
                setattr(record, name, getattr(job, name))
            for key, value in extra.items():
                setattr(record, key, value)
            session.add(record)
            session.commit()
            job._saved = time.time()
            return record.id
    except Exception:  # noqa: BLE001 - the job runs whether or not it can be recorded
        logger.debug("Could not record job", exc_info=True)
        return None


def start(kind: str, title: str, href: str, **links) -> Job:
    from wardrobe.limits import latest

    job = Job(0, kind, title, href, limits_at_start=latest(), **links)
    job.id = _save(job) or next(_fallback_ids)
    with _lock:
        _jobs[job.id] = job
        finished = sorted((j for j in _jobs.values() if not j.active), key=lambda j: j.finished)
        for old in finished[:-KEEP_FINISHED]:
            del _jobs[old.id]
    return job


def set_stage(job: Job, stage: str) -> None:
    """Show what the job does now (saved for other processes, at most every few seconds)."""
    job.stage = stage
    if job.id > 0 and time.time() - job._saved >= STAGE_SAVE_SECONDS:
        _save(job)


def begin(job: Job) -> None:
    """The job's turn has come: its time and usage count from now, not from when it was
    queued behind others."""
    from wardrobe.limits import latest

    job.begun, job.started, job.limits_at_start = True, time.time(), latest()
    if job.id > 0:
        _save(job)


def finish(job: Job, error: str = "") -> None:
    from wardrobe.limits import used_since

    job.finished = time.time()
    if not job.begun:
        job.started = job.finished  # it took no time and used nothing
    job.error = "" if job.cancelled else error
    job.stage = "cancelled" if job.cancelled else ("failed" if error else "done")
    job.used_five_hour = used_since(job.limits_at_start).get("five_hour") if job.begun else None
    if job.id > 0:
        _save(job, used_five_hour=job.used_five_hour)


def get(job_id: int) -> Job | None:
    return _jobs.get(job_id) or next((j for j in _external() if j.id == job_id), None)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists, owned by someone else
    return True


def _external() -> list[Job]:
    """Jobs of other app processes: running ones, and the recently finished."""
    from sqlmodel import Session, col, select

    from wardrobe.models import JobRecord

    try:
        with Session(_engine()) as session:
            query = (
                select(JobRecord)
                .where(JobRecord.pid != os.getpid())
                .order_by(col(JobRecord.id).desc())
                .limit(200)
            )
            records = list(session.exec(query))
            found, recent = [], 0
            for r in records:
                if r.finished is None and not _alive(r.pid):  # its process died
                    r.finished, r.stage = time.time(), "interrupted"
                    session.add(r)
                if r.finished is not None:
                    recent += 1
                    if recent > KEEP_FINISHED:
                        continue
                found.append(
                    Job(r.id, r.kind, r.title, r.href, r.inspiration_id, r.piece_id, r.stage,
                        r.started, r.finished, r.cancel_requested, r.error, external=True,
                        used_five_hour=r.used_five_hour,
                        **{name: getattr(r, name) for name in RESULT})
                )  # fmt: skip
            session.commit()
            return found
    except Exception:  # noqa: BLE001 - no database yet: nothing external to show
        return []


def all_jobs() -> list[Job]:
    with _lock:
        mine = list(_jobs.values())
    known = {j.id for j in mine}
    every = mine + [j for j in _external() if j.id not in known]
    return sorted(every, key=lambda j: (not j.active, -j.started))


def active_for(*, inspiration_id: int | None = None, piece_id: int | None = None) -> list[Job]:
    return [
        j
        for j in all_jobs()
        if j.active
        and (inspiration_id is None or j.inspiration_id == inspiration_id)
        and (piece_id is None or j.piece_id == piece_id)
    ]


def cancel(job_id: int) -> bool:
    """Stop the job's running AI calls; it then ends as "cancelled".

    A job of another process is asked to stop through the database.
    """
    job = _jobs.get(job_id)
    if job is None:
        return _request_cancel(job_id)
    if not job.active:
        return False
    job.cancelled = True
    if job.piece_id is not None and not job.begun:  # in a queue: no need to wait for its turn
        finish(job)
        return True
    for process in list(job.processes):
        if process.poll() is None:
            process.kill()
    return True


def _request_cancel(job_id: int) -> bool:
    from sqlmodel import Session

    from wardrobe.models import JobRecord

    try:
        with Session(_engine()) as session:
            record = session.get(JobRecord, job_id)
            if record is None or record.finished is not None:
                return False
            record.cancel_requested = True
            session.add(record)
            session.commit()
            return True
    except Exception:  # noqa: BLE001
        return False


def _cancel_requested(job: Job) -> bool:
    """Whether another process asked to cancel this job (checked every few seconds)."""
    from sqlmodel import Session

    from wardrobe.models import JobRecord

    if job.id <= 0 or time.time() - job._checked < CANCEL_POLL_SECONDS:
        return False
    job._checked = time.time()
    try:
        with Session(_engine()) as session:
            record = session.get(JobRecord, job.id)
            return bool(record and record.cancel_requested)
    except Exception:  # noqa: BLE001
        return False


def cancelled() -> bool:
    """Whether the job this thread works for was cancelled."""
    job = _jobs.get(CURRENT_JOB.get() or 0)
    if job and not job.cancelled and _cancel_requested(job):
        cancel(job.id)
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
    begin(job)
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


def estimate(kind: str) -> float | None:
    """Typical % of the 5-hour limit one job of this kind used (median of past jobs)."""
    from sqlmodel import Session, col, select

    from wardrobe.models import JobRecord

    try:
        with Session(_engine()) as session:
            used = session.exec(
                select(JobRecord.used_five_hour)
                .where(
                    JobRecord.kind == kind,
                    JobRecord.stage == "done",
                    col(JobRecord.used_five_hour) > 0,
                )
                .order_by(col(JobRecord.id).desc())
                .limit(20)
            ).all()
    except Exception:  # noqa: BLE001
        return None
    return round(median(used), 1) if used else None


def estimate_minutes(kind: str) -> float | None:
    """Typical duration of one job of this kind (median of past jobs)."""
    from sqlmodel import Session, col, select

    from wardrobe.models import JobRecord

    try:
        with Session(_engine()) as session:
            times = session.exec(
                select(JobRecord.started, JobRecord.finished)
                .where(
                    JobRecord.kind == kind,
                    JobRecord.stage == "done",
                    col(JobRecord.finished).is_not(None),
                )
                .order_by(col(JobRecord.id).desc())
                .limit(20)
            ).all()
    except Exception:  # noqa: BLE001
        return None
    return median((end - start) / 60 for start, end in times) if times else None
