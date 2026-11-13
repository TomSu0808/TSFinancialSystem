"""首页全账户问答接口（按用户隔离）。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from auth import get_current_user
from database import get_session
from models import PortfolioChatMessage, PortfolioChatMessageCreate, User
import portfolio_chat as chat_service

router = APIRouter(prefix="/api/portfolio-chat", tags=["portfolio-chat"])


@router.get("/status")
def get_chat_status(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    return chat_service.status(session, user)


@router.get("/messages")
def list_chat_messages(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    return [m.model_dump() for m in chat_service.list_messages(session, user)]


@router.post("/messages", response_model=PortfolioChatMessage)
def create_chat_message(
    data: PortfolioChatMessageCreate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    try:
        return chat_service.start_question(
            session, user, data.question, data.use_web_search,
            data.display_currency, data.request_id,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/messages/{message_id}/cancel")
def cancel_chat_message(
    message_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    message = session.get(PortfolioChatMessage, message_id)
    if not message or message.user_id != user.id:
        raise HTTPException(404, "消息不存在")
    return chat_service.cancel_message(session, user, message)


@router.delete("/messages")
def clear_chat_messages(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    return chat_service.clear_history(session, user)