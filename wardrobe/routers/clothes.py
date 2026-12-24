"""Add many clothes at once: upload photos, let the AI describe them, check, add."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from wardrobe import clothes
from wardrobe.clothes import MAX_PHOTOS, AlreadyAdded
from wardrobe.models import ItemDraft
from wardrobe.profile import get_profile
from wardrobe.routers.wardrobe import usual_sizes
from wardrobe.storage import NotAnImage
from wardrobe.web import SessionDep, get_or_404, redirect, starting, templates

router = APIRouter(prefix="/wardrobe/import", tags=["wardrobe"])


@router.get("")
def choose_photos(request: Request, session: SessionDep, error: str = ""):
    return templates.TemplateResponse(
        request,
        "wardrobe/import.html",
        {"max_photos": MAX_PHOTOS, "waiting": clothes.count_drafts(session), "error": error},
    )


@router.post("")
def add_photos(
    session: SessionDep,
    background: BackgroundTasks,
    photos: Annotated[list[UploadFile], File()],
):
    """Every photo in one form: how it works without JavaScript."""
    problems = []
    for photo in [p for p in photos if p.filename][:MAX_PHOTOS]:
        try:
            clothes.add_photo(session, photo.file.read(clothes.MAX_BYTES + 1))
        except AlreadyAdded:
            problems.append(f"{photo.filename}: already added")
        except NotAnImage as exc:
            problems.append(f"{photo.filename}: {exc}")
    start(session, background)
    return redirect(clothes.CHECK_URL, "; ".join(problems)[:500] or None)


@router.post("/photo")
def add_one_photo(
    session: SessionDep,
    background: BackgroundTasks,
    photo: Annotated[UploadFile, File()],
    anyway: Annotated[bool, Form()] = False,
):
    """One photo of many (static/clothes.js sends them one by one)."""
    try:
        draft = clothes.add_photo(session, photo.file.read(clothes.MAX_BYTES + 1), anyway)
    except AlreadyAdded:
        return JSONResponse({"problem": "duplicate"}, status_code=409)
    except NotAnImage as exc:
        return JSONResponse({"problem": str(exc)}, status_code=400)
    answer = {"id": draft.id}
    start(session, background, uploading=True)  # no need to wait for the last photo
    return answer


def start(session, background: BackgroundTasks, uploading: bool = False) -> None:
    if job := clothes.start_recognition(session, uploading):
        background.add_task(clothes.recognise, job.id)


@router.post("/recognise")
def recognise(session: SessionDep, background: BackgroundTasks):
    start(session, background)
    return redirect(clothes.CHECK_URL)


@router.get("/check")
def check(request: Request, session: SessionDep, error: str = ""):
    drafts = clothes.drafts(session)
    working = clothes.running_job()
    missed = [] if working else [d for d in drafts if not d.described and not d.ready]
    doubtful = [] if working else [d for d in drafts if d.doubtful]
    return templates.TemplateResponse(
        request,
        "wardrobe/import_check.html",
        {
            "drafts": drafts,
            "working": working,
            "missed": missed,
            "untried": [d for d in missed if not d.tried],
            # Rows hold still while the AI works; then those to look at come first.
            "groups": [("doubtful", doubtful), ("fine", [d for d in drafts if d not in doubtful])],
            "usual_sizes": usual_sizes(get_profile(session)),
            "error": error,
        },
    )


@router.post("/save")
async def save(request: Request, session: SessionDep):
    """A field the owner just changed; answers what else changed with it."""
    changed = clothes.save_fields(session, await request.form())
    return {str(draft.id): {"size": draft.size} for draft in changed}


@router.post("/add")
async def add(request: Request, session: SessionDep):
    form = await request.form()
    first_steps = starting()
    clothes.save_fields(session, form, typed=False)
    # Without a name on the page the AI answered after it was shown: not checked by anyone.
    seen = [int(n) for n in form.getlist("draft") if str(form.get(f"name-{n}", "")).strip()]
    items = clothes.add_items(session, seen)
    if not items:
        return redirect(clothes.CHECK_URL, "Nothing added yet: each item needs a kind and a name.")
    added = ",".join(str(item.id) for item in items)
    return redirect(f"/?done=items&added={added}" if first_steps else f"/wardrobe?added={added}")


@router.post("/undo")
def undo(session: SessionDep, ids: Annotated[str, Form()]):
    clothes.take_back(session, [int(n) for n in ids.split(",") if n.isdigit()])
    return redirect(clothes.CHECK_URL)


@router.post("/{draft_id}/remove")
def remove(session: SessionDep, draft_id: int):
    clothes.remove_draft(session, get_or_404(session, ItemDraft, draft_id))
    return redirect(clothes.CHECK_URL)
