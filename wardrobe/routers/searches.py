"""Searches: what the AI is doing now, cancelling it, and how much of the plan it used."""

from fastapi import APIRouter, Request, Response

from wardrobe import jobs
from wardrobe.web import RELOAD, back_to, from_htmx, redirect, templates

router = APIRouter(prefix="/searches", tags=["searches"])


@router.get("")
def list_searches(request: Request):
    return templates.TemplateResponse(request, "searches.html", {"jobs": jobs.all_jobs()})


@router.get("/list")
def search_rows(request: Request):
    """The list alone, polled by the page while searches run."""
    return templates.TemplateResponse(request, "_searches.html", {"jobs": jobs.all_jobs()})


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
