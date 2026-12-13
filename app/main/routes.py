"""Main dashboard and static about page routes."""

from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from utils import get_welcome_message

from ..core.auth import get_current_user
from ..core.database import get_db
from ..core.templates import render_template
from ..models import Flashcard, Note, User

router = APIRouter()


@router.get("/", response_class=HTMLResponse, name="home")
def home(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """Render the home dashboard with recent notes and flashcards due for review."""
    welcome_msg = None
    recent_notes = []
    cards_to_review = []

    if current_user is not None:
        welcome_msg = get_welcome_message(current_user.name)
        try:
            recent_notes = db.scalars(
                select(Note)
                .where(Note.in_bin != True)  # noqa: E712
                .where(Note.user_id == current_user.id)
                .order_by(Note.last_opened.desc())
            ).all()
        except Exception:
            recent_notes = []
        try:
            cards_to_review = db.scalars(
                select(Flashcard)
                .where(Flashcard.user_id == current_user.id)
                .where(Flashcard.is_saved == True)  # noqa: E712
                .where(Flashcard.incorrect_ratio > 0.0)
                .order_by(Flashcard.incorrect_ratio.desc())
                .limit(5)
            ).all()
        except Exception:
            cards_to_review = []

    return render_template(
        request,
        "index.html",
        welcome_msg=welcome_msg,
        recent_notes=recent_notes[:5],
        cards_to_review=cards_to_review,
    )


@router.get("/about", response_class=HTMLResponse, name="about")
def about(request: Request):
    """Render the static about page."""
    return render_template(request, "about.html")
