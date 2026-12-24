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
def conversations(request: Request, session: SessionDep, error: str = "", message: str = ""):
    chats = session.exec(select(Conversation).order_by(col(Conversation.created_at).desc())).all()
    return templates.TemplateResponse(
        request,
        "stylist/list.html",
        {"conversations": chats, "error": error, "message": message},
    )


@router.post("")
def start(request: Request, session: SessionDep, message: Annotated[str, Form()]):
    if not message.strip():
        return redirect("/stylist", "Write a message first")
    conversation = Conversation()
    session.add(conversation)
    session.commit()
    _, error = ai_module.run_ai(lambda ai: reply(session, conversation, message.strip(), ai))
    if error:  # don't keep an empty conversation around
        session.delete(conversation)
        session.commit()
        return conversations(request, session, no_answer(error), message)
    return redirect(f"/stylist/{conversation.id}")


def no_answer(error: str) -> str:
    return (
        f"The stylist did not answer. Your question is still here, so you can ask again. ({error})"
    )


def chat_page(request: Request, conversation: Conversation, error: str = "", message: str = ""):
    return templates.TemplateResponse(
        request,
        "stylist/chat.html",
        {"conversation": conversation, "error": error, "message": message},
    )


@router.get("/{conversation_id}")
def show(request: Request, session: SessionDep, conversation_id: int):
    return chat_page(request, get_or_404(session, Conversation, conversation_id))


@router.post("/{conversation_id}")
def send(
    request: Request, session: SessionDep, conversation_id: int, message: Annotated[str, Form()]
):
    conversation = get_or_404(session, Conversation, conversation_id)
    if not message.strip():
        return chat_page(request, conversation, "Write a message first")
    _, error = ai_module.run_ai(lambda ai: reply(session, conversation, message.strip(), ai))
    if error:
        return chat_page(request, conversation, no_answer(error), message)
    return redirect(f"/stylist/{conversation_id}#last")


@router.post("/{conversation_id}/delete")
def delete(session: SessionDep, conversation_id: int):
    session.delete(get_or_404(session, Conversation, conversation_id))
    session.commit()
    return redirect("/stylist")
