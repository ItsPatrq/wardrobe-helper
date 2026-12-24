"""Searches: what the AI is doing now, cancelling it, and how much of the plan it used."""

from fastapi import APIRouter, Request, Response

from wardrobe import jobs
from wardrobe.web import RELOAD, back_to, from_htmx, redirect, templates

router = APIRouter(prefix="/searches", tags=["searches"])


def rows(request: Request, template: str):
    every = jobs.all_jobs()
    return templates.TemplateResponse(request, template, {"jobs": every, "again": again(every)})


def again(every: list[jobs.Job]) -> dict[int, dict]:
    """Where to repeat each failed search, by job id; not once it was searched anew."""
    found: dict[int, dict] = {}
    seen = set()
    for job in every:  # running first, then the newest
        target = (job.inspiration_id, job.piece_id)
        if target in seen or job.inspiration_id is None:
            continue
        seen.add(target)
        if job.active or job.stage not in ("failed", "interrupted"):
            continue
        kind, _, mode = job.kind.rstrip(")").partition(" (")
        if job.piece_id is None:
            url = f"/inspirations/{job.inspiration_id}/shop"  # identifies the pieces if needed
        else:
            action = "lookalikes" if kind == "lookalikes" else "find"
            url = f"/shopping/pieces/{job.piece_id}/{action}"
        found[job.id] = {"url": url, "mode": mode}
    return found


@router.get("")
def list_searches(request: Request):
    return rows(request, "searches.html")


@router.get("/list")
def search_rows(request: Request):
    """The list alone, polled by the page while searches run."""
    return rows(request, "_searches.html")


@router.get("/{job_id}/bar")
def job_bar(request: Request, job_id: int):
    """A running search's bar; once it ends the page reloads to show the results."""
    job = jobs.get(job_id)
    if job is None or not job.active:
        return Response(headers=RELOAD)
    return templates.TemplateResponse(request, "_job_bar.html", {"job": job})


@router.post("/{job_id}/cancel")
def cancel_search(request: Request, job_id: int):
    jobs.cancel(job_id)
    if from_htmx(request):  # the button's own bar or list, now saying "cancelling"
        if request.headers.get("hx-target") == "search-list":
            return search_rows(request)
        return job_bar(request, job_id)
    return redirect(back_to(request, "/searches"))
