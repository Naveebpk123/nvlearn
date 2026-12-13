"""Persistent chat session listing, retrieval, renaming, and deletion routes."""

import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..core.auth import require_user
from ..core.database import get_db
from ..models import ChatSession, User

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/chat/sessions", name="list_sessions")
def list_sessions(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """List all sessions for the current user."""
    try:
        sessions = db.scalars(
            select(ChatSession)
            .where(ChatSession.user_id == current_user.id)
            .order_by(ChatSession.updated_at.desc())
        ).all()
    except SQLAlchemyError as e:
        logger.error("[list_sessions] DB error: %s", e)
        return JSONResponse({"error": "Could not load sessions."}, status_code=500)

    return JSONResponse(
        [
            {
                "id": s.id,
                "title": s.title,
                "message_count": len(s.messages),
                "updated_at": s.updated_at.isoformat(),
            }
            for s in sessions
        ]
    )


@router.get("/api/chat/sessions/{session_id}", name="get_session")
def get_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Get a specific session and its messages."""
    chat_session = db.get(ChatSession, session_id)
    if not chat_session or chat_session.user_id != current_user.id:
        return JSONResponse({"error": "Session not found"}, status_code=404)

    return JSONResponse(
        {
            "id": chat_session.id,
            "title": chat_session.title,
            "messages": [
                {
                    "role": m.role,
                    "content": m.content,
                    "created_at": m.created_at.isoformat(),
                }
                for m in chat_session.messages
            ],
        }
    )


@router.delete("/api/chat/sessions/{session_id}", name="delete_session")
def delete_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Delete a specific session."""
    chat_session = db.get(ChatSession, session_id)
    if not chat_session or chat_session.user_id != current_user.id:
        return JSONResponse({"error": "Session not found"}, status_code=404)

    try:
        db.delete(chat_session)
        db.commit()
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[delete_session] DB error: %s", e)
        return JSONResponse({"error": "Could not delete session."}, status_code=500)

    return JSONResponse({"status": "deleted"})


@router.post("/api/chat/sessions/{session_id}/rename", name="rename_session")
async def rename_session(
    session_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Rename a specific chat session."""
    chat_session = db.get(ChatSession, session_id)
    if not chat_session or chat_session.user_id != current_user.id:
        return JSONResponse({"error": "Session not found"}, status_code=404)

    try:
        data = await request.json()
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    title = (data.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Title cannot be empty."}, status_code=400)
    if len(title) > 200:
        return JSONResponse(
            {"error": "Title must be 200 characters or fewer."}, status_code=400
        )

    try:
        db.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(
                title=title,
                updated_at=chat_session.updated_at,
            )
        )
        db.commit()
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[rename_session] DB error: %s", e)
        return JSONResponse({"error": "Could not rename session."}, status_code=500)

    return JSONResponse({"status": "renamed", "title": title})
