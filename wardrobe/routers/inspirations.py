"""Inspiration library: looks to recreate, broken down into pieces."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.ai import AIError
from wardrobe.inspirations import analyze
from wardrobe.matching import similar_items
from wardrobe.models import Inspiration, InspirationPiece, PieceBase
from wardrobe.storage import delete_media, save_image
from wardrobe.web import SessionDep, templates

router = APIRouter(prefix="/inspirations", tags=["inspirations"])


def get_inspiration(session: SessionDep, inspiration_id: int) -> Inspiration:
    inspiration = session.get(Inspiration, inspiration_id)
    if inspiration is None:
        raise HTTPException(status_code=404, detail="Inspiration not found")
    return inspiration


def run_analysis(session: SessionDep, inspiration: Inspiration) -> str | None:
    """Analyse with AI when enabled; return an error message to show, if any."""
    ai = ai_module.get_ai()
    if ai is None:
        return None
    try:
        analyze(session, inspiration, ai)
    except AIError as exc:
        return str(exc)
    return None


def detail_url(inspiration_id: int, error: str | None = None) -> RedirectResponse:
    query = f"?{urlencode({'error': error[:300]})}" if error else ""
    return RedirectResponse(f"/inspirations/{inspiration_id}{query}", status_code=303)


@router.get("")
def list_inspirations(request: Request, session: SessionDep):
    inspirations = session.exec(
        select(Inspiration).order_by(col(Inspiration.created_at).desc())
    ).all()
    return templates.TemplateResponse(
        request, "inspirations/list.html", {"inspirations": inspirations}
    )


@router.post("")
def create_inspiration(
    session: SessionDep,
    photo: Annotated[UploadFile, File()],
    source: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    path = save_image(photo, "inspirations")
    if path is None:
        raise HTTPException(status_code=400, detail="A photo is required")
    inspiration = Inspiration(photo=path, source=source, notes=notes)
    session.add(inspiration)
    session.commit()
    return detail_url(inspiration.id, run_analysis(session, inspiration))


@router.get("/{inspiration_id}")
def show_inspiration(request: Request, session: SessionDep, inspiration_id: int, error: str = ""):
    inspiration = get_inspiration(session, inspiration_id)
    matches = similar_items(session, inspiration.pieces)
    return templates.TemplateResponse(
        request,
        "inspirations/detail.html",
        {
            "inspiration": inspiration,
            "pieces": list(zip(inspiration.pieces, matches, strict=True)),
            "ai_enabled": ai_module.get_ai() is not None,
            "error": error,
        },
    )


@router.post("/{inspiration_id}/analyze")
def reanalyze(session: SessionDep, inspiration_id: int):
    inspiration = get_inspiration(session, inspiration_id)
    return detail_url(inspiration_id, run_analysis(session, inspiration))


@router.post("/{inspiration_id}/delete")
def delete_inspiration(session: SessionDep, inspiration_id: int):
    inspiration = get_inspiration(session, inspiration_id)
    media = [inspiration.photo, *(piece.crop for piece in inspiration.pieces)]
    session.delete(inspiration)
    session.commit()
    for path in media:
        delete_media(path)
    return RedirectResponse("/inspirations", status_code=303)


@router.post("/{inspiration_id}/pieces")
def add_piece(session: SessionDep, inspiration_id: int, data: Annotated[PieceBase, Form()]):
    get_inspiration(session, inspiration_id)
    session.add(InspirationPiece(**data.model_dump(), inspiration_id=inspiration_id))
    session.commit()
    return detail_url(inspiration_id)


def get_piece(session: SessionDep, piece_id: int) -> InspirationPiece:
    piece = session.get(InspirationPiece, piece_id)
    if piece is None:
        raise HTTPException(status_code=404, detail="Piece not found")
    return piece


@router.post("/pieces/{piece_id}")
def update_piece(session: SessionDep, piece_id: int, data: Annotated[PieceBase, Form()]):
    piece = get_piece(session, piece_id)
    piece.sqlmodel_update(data.model_dump())
    session.commit()
    return detail_url(piece.inspiration_id)


@router.post("/pieces/{piece_id}/delete")
def delete_piece(session: SessionDep, piece_id: int):
    piece = get_piece(session, piece_id)
    inspiration_id, crop = piece.inspiration_id, piece.crop
    session.delete(piece)
    session.commit()
    delete_media(crop)
    return detail_url(inspiration_id)
