"""Chat with the AI stylist."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from sqlmodel import col, select

from wardrobe import ai as ai_module
from wardrobe.models import Conversation
from wardrobe.stylist import reply
from wardrobe.web import SessionDep, get_or_404, redirect, templates

router = APIRouter(prefix="/stylist", tags=["stylist"])


@router.get("")
def conversations(request: Request, session: SessionDep):
    chats = session.exec(select(Conversation).order_by(col(Conversation.created_at).desc())).all()
    return templates.TemplateResponse(request, "stylist/list.html", {"conversations": chats})


@router.post("")
def start(session: SessionDep, message: Annotated[str, Form()]):
    conversation = Conversation()
    session.add(conversation)
    session.commit()
    return send(session, conversation.id, message)


@router.get("/{conversation_id}")
def show(request: Request, session: SessionDep, conversation_id: int, error: str = ""):
    conversation = get_or_404(session, Conversation, conversation_id)
    return templates.TemplateResponse(
        request, "stylist/chat.html", {"conversation": conversation, "error": error}
    )


@router.post("/{conversation_id}")
def send(session: SessionDep, conversation_id: int, message: Annotated[str, Form()]):
    conversation = get_or_404(session, Conversation, conversation_id)
    _, error = ai_module.run_ai(lambda ai: reply(session, conversation, message.strip(), ai))
    return redirect(f"/stylist/{conversation_id}", error)


@router.post("/{conversation_id}/delete")
def delete(session: SessionDep, conversation_id: int):
    session.delete(get_or_404(session, Conversation, conversation_id))
    session.commit()
    return redirect("/stylist")
