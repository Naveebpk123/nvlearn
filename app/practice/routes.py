"""Flashcards, quizzes, attempt tracking, and Practice Hub analytics routes."""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Config
from ..core.auth import require_user
from ..core.database import get_db
from ..core.templates import render_template
from ..models import Flashcard, Quiz, QuizAttempt, User

logger = logging.getLogger(__name__)
router = APIRouter()


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@router.get("/flashcards/{flashcard_id}", response_class=HTMLResponse, name="view_flashcards")
def view_flashcards(
    flashcard_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the flashcard study view for an owned set, or 404."""
    flashcard_obj = db.get(Flashcard, flashcard_id)
    if not flashcard_obj or flashcard_obj.user_id != current_user.id:
        logger.warning(
            "[view_flashcards] Flashcard not found or unauthorized — flashcard_id=%s, user_id=%s",
            flashcard_id,
            current_user.id,
        )
        raise HTTPException(status_code=404, detail="Flashcards not found")
    return render_template(
        request,
        "view-flashcards.html",
        flashcards=flashcard_obj.card_data[1:],
        cards_id=flashcard_obj.id,
        is_saved=flashcard_obj.is_saved,
    )


@router.post("/save-flashcards/{flashcard_id}", name="save_flashcard")
async def save_flashcard(
    flashcard_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Mark an owned flashcard set as saved and update its incorrect_ratio."""
    flashcard_obj = db.get(Flashcard, flashcard_id)
    if flashcard_obj and flashcard_obj.user_id == current_user.id:
        payload = await _json_body(request)
        incorrect_attempts = payload.get("incorrect_attempts", 0)
        flashcard_count = len(flashcard_obj.card_data) - 1
        was_saved = flashcard_obj.is_saved
        flashcard_obj.is_saved = True
        flashcard_obj.incorrect_ratio = (
            (incorrect_attempts / flashcard_count) if flashcard_count > 0 else 0.0
        )
        db.commit()
        return JSONResponse({"status": "updated" if was_saved else "saved"})
    return JSONResponse({"status": "failed"})


@router.post("/delete-flashcards/{flashcard_id}", name="delete_flashcard")
def delete_flashcard(
    flashcard_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Delete an owned flashcard set and return a [message, level] JSON list."""
    flashcard_obj = db.get(Flashcard, flashcard_id)
    if flashcard_obj and flashcard_obj.user_id == current_user.id:
        db.delete(flashcard_obj)
        db.commit()
        return JSONResponse(["Set deleted", "success"])
    return JSONResponse(["Failed to delete", "error"])


@router.post("/rename-flashcards/{flashcard_id}", name="rename_flashcards")
async def rename_flashcards(
    flashcard_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Rename an owned flashcard set and return the updated title."""
    flashcard_obj = db.get(Flashcard, flashcard_id)
    if not flashcard_obj or flashcard_obj.user_id != current_user.id:
        return JSONResponse({"error": "Flashcard set not found"}, status_code=404)
    data = await _json_body(request)
    raw_title = data.get("title")
    new_title = raw_title.strip() if isinstance(raw_title, str) else ""
    if not new_title:
        return JSONResponse({"error": "Title cannot be empty"}, status_code=400)
    if len(new_title) > 200:
        return JSONResponse({"error": "Title cannot exceed 200 characters"}, status_code=400)
    flashcard_obj.title = new_title
    db.commit()
    return JSONResponse({"title": flashcard_obj.title})


@router.get("/quiz/{quiz_id}", response_class=HTMLResponse, name="take_quiz")
def take_quiz(
    quiz_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the quiz-taking page for an owned quiz, or render with error=True if unauthorized."""
    quiz_obj = db.get(Quiz, quiz_id)
    if not quiz_obj or quiz_obj.user_id != current_user.id:
        logger.warning(
            "[take_quiz] Quiz not found or unauthorized — quiz_id=%s, user_id=%s",
            quiz_id,
            current_user.id,
        )
        return render_template(
            request, "take-quiz.html", quiz_id=quiz_id, quiz_data_json="[]", error=True
        )

    raw_data = quiz_obj.quiz_data
    if isinstance(raw_data, str):
        try:
            raw_data = json.loads(raw_data)
        except Exception:
            pass

    if isinstance(raw_data, dict) and "questions" in raw_data:
        raw_data = raw_data["questions"]
    elif isinstance(raw_data, dict) and "quiz" in raw_data:
        raw_data = raw_data["quiz"]

    return render_template(
        request,
        "take-quiz.html",
        quiz_id=quiz_id,
        quiz_data_json=json.dumps(raw_data),
        error=False,
    )


@router.post("/get-quiz-data/{quiz_id}", name="get_quiz_data")
def get_quiz_data(
    quiz_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Return the raw JSON questions payload for an owned quiz, or 404."""
    quiz_obj = db.get(Quiz, quiz_id)
    if not quiz_obj or quiz_obj.user_id != current_user.id:
        logger.warning(
            "[get_quiz_data] Quiz not found or unauthorized — quiz_id=%s, user_id=%s",
            quiz_id,
            current_user.id,
        )
        return JSONResponse({"error": "Quiz not found"}, status_code=404)
    return JSONResponse(quiz_obj.quiz_data)


@router.post("/save-quiz/{quiz_id}", name="save_quiz")
async def save_quiz(
    quiz_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Mark an owned quiz as saved and record a QuizAttempt row."""
    quiz_obj = db.get(Quiz, quiz_id)
    if not quiz_obj or quiz_obj.user_id != current_user.id:
        logger.warning(
            "[save_quiz] Quiz not found or unauthorized — quiz_id=%s, user_id=%s",
            quiz_id,
            current_user.id,
        )
        return JSONResponse({"error": "failed"})
    payload = await _json_body(request)
    total_questions = payload.get("total_questions", 0)
    correct_answers = payload.get("correct_answers", 0)
    incorrect_answers = payload.get("incorrect_answers", 0)
    quiz_obj.is_saved = True
    attempt = QuizAttempt(
        user_id=current_user.id,
        correct_answers=correct_answers,
        incorrect_answers=incorrect_answers,
        unanswered=total_questions - (correct_answers + incorrect_answers),
    )
    quiz_obj.attempts.append(attempt)
    db.commit()
    return JSONResponse({"status": "saved"})


@router.post("/rename-quiz/{quiz_id}", name="rename_quiz")
async def rename_quiz(
    quiz_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Rename an owned quiz and return the updated title."""
    quiz_obj = db.get(Quiz, quiz_id)
    if not quiz_obj or quiz_obj.user_id != current_user.id:
        return JSONResponse({"error": "Quiz not found"}, status_code=404)
    data = await _json_body(request)
    new_title = (data.get("title") or "").strip()
    if not new_title:
        return JSONResponse({"error": "Title cannot be empty"}, status_code=400)
    quiz_obj.title = new_title[:200]
    db.commit()
    return JSONResponse({"title": quiz_obj.title})


@router.post("/delete-quiz/{quiz_id}", name="delete_quiz")
def delete_quiz(
    quiz_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Delete an owned quiz (cascading to attempts)."""
    quiz_obj = db.get(Quiz, quiz_id)
    if quiz_obj and quiz_obj.user_id == current_user.id:
        db.delete(quiz_obj)
        db.commit()
        return JSONResponse(["Quiz deleted", "success"])
    return JSONResponse(["Failed to delete", "error"])


@router.get("/quiz-attempts/{quiz_id}", name="quiz_attempts")
def quiz_attempts(
    quiz_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Return attempt history (most recent first) and average scores for an owned quiz."""
    quiz_obj = db.get(Quiz, quiz_id)
    if not quiz_obj or quiz_obj.user_id != current_user.id:
        logger.warning(
            "[quiz_attempts] Quiz not found or unauthorized — quiz_id=%s, user_id=%s",
            quiz_id,
            current_user.id,
        )
        return JSONResponse({"error": "Quiz not found"}, status_code=404)
    attempts_data = []
    for attempt in quiz_obj.attempts:
        total = attempt.correct_answers + attempt.incorrect_answers + attempt.unanswered
        pct = round((attempt.correct_answers * 100.0 / total), 2) if total > 0 else 0.0
        attempts_data.append(
            {
                "correct_answers": attempt.correct_answers,
                "incorrect_answers": attempt.incorrect_answers,
                "unanswered": attempt.unanswered,
                "total_questions": total,
                "percentage_score": pct,
            }
        )
    averages = {
        "average_correct": (
            sum(a["correct_answers"] for a in attempts_data) / len(attempts_data)
            if attempts_data
            else 0
        ),
        "average_incorrect": (
            sum(a["incorrect_answers"] for a in attempts_data) / len(attempts_data)
            if attempts_data
            else 0
        ),
        "average_unanswered": (
            sum(a["unanswered"] for a in attempts_data) / len(attempts_data)
            if attempts_data
            else 0
        ),
        "average_percentage": (
            sum(a["percentage_score"] for a in attempts_data) / len(attempts_data)
            if attempts_data
            else 0
        ),
    }
    return JSONResponse({"attempts": attempts_data[::-1], "averages": averages})


@router.get("/practice-hub", response_class=HTMLResponse, name="practice_hub")
def practice_hub(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the Practice Hub with saved flashcards, quizzes, and aggregated performance charts."""
    all_flashcards = db.scalars(
        select(Flashcard)
        .where(Flashcard.user_id == current_user.id)
        .where(Flashcard.is_saved == True)  # noqa: E712
    ).all()
    all_quizzes = db.scalars(
        select(Quiz)
        .where(Quiz.user_id == current_user.id)
        .where(Quiz.is_saved == True)  # noqa: E712
    ).all()

    all_attempts = []
    all_tags = []
    quiz_stats_by_tag = {}
    overall_stats = {}
    graph_data = None
    recent_attempts_graph_data = None

    if all_quizzes:
        for quiz in all_quizzes:
            all_attempts.extend(quiz.attempts)
            all_tags.extend(quiz.tags)

        all_correct_percentages = [
            (a.correct_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
            for a in all_attempts
            if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
        ]
        all_incorrect_percentages = [
            (a.incorrect_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
            for a in all_attempts
            if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
        ]
        all_unanswered_percentages = [
            (a.unanswered * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
            for a in all_attempts
            if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
        ]

        average_correct = (
            round(sum(all_correct_percentages) / len(all_correct_percentages), 2)
            if all_correct_percentages
            else 0.0
        )
        average_incorrect = (
            round(sum(all_incorrect_percentages) / len(all_incorrect_percentages), 2)
            if all_incorrect_percentages
            else 0.0
        )
        average_unanswered = (
            round(sum(all_unanswered_percentages) / len(all_unanswered_percentages), 2)
            if all_unanswered_percentages
            else 0.0
        )

        recent_attempts = sorted(all_attempts, key=lambda a: a.attempted_at, reverse=True)[:5]
        recent_correct = [
            (a.correct_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
            for a in recent_attempts
            if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
        ]
        recent_incorrect = [
            (a.incorrect_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
            for a in recent_attempts
            if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
        ]
        recent_unanswered = [
            (a.unanswered * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
            for a in recent_attempts
            if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
        ]

        overall_stats = {
            "total_quizzes": len(all_quizzes),
            "average_correct_answers_percentage": average_correct,
            "average_incorrect_answers_percentage": average_incorrect,
            "average_unanswered_percentage": average_unanswered,
            "recent_attempts_data": {
                "recent_attempts_average_correct": (
                    round(sum(recent_correct) / len(recent_correct), 2)
                    if recent_correct
                    else 0.0
                ),
                "recent_attempts_average_incorrect": (
                    round(sum(recent_incorrect) / len(recent_incorrect), 2)
                    if recent_incorrect
                    else 0.0
                ),
                "recent_attempts_average_unanswered": (
                    round(sum(recent_unanswered) / len(recent_unanswered), 2)
                    if recent_unanswered
                    else 0.0
                ),
            },
        }

        tag_counts: dict[str, int] = {}
        for tag in all_tags:
            clean_tag = tag.strip()
            tag_counts[clean_tag] = tag_counts.get(clean_tag, 0) + 1

        capitalised_default_tags = [tag.title() for tag in Config.DEFAULT_TAGS]
        main_tags = list(
            {
                tag.title()
                for tag, count in tag_counts.items()
                if count > 2 or tag.title() in capitalised_default_tags
            }
        )

        if main_tags:
            for tag in main_tags:
                related_quizzes = [
                    quiz
                    for quiz in all_quizzes
                    if tag.lower() in [t.lower() for t in quiz.tags]
                ]
                tag_attempts = []
                for quiz in related_quizzes:
                    tag_attempts.extend(quiz.attempts)

                tag_correct = [
                    (a.correct_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
                    for a in tag_attempts
                    if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
                ]
                tag_incorrect = [
                    (a.incorrect_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
                    for a in tag_attempts
                    if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
                ]
                tag_unanswered = [
                    (a.unanswered * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
                    for a in tag_attempts
                    if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
                ]

                recent_tag_attempts = sorted(
                    tag_attempts, key=lambda a: a.attempted_at, reverse=True
                )[:5]
                tag_recent_correct = [
                    (a.correct_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
                    for a in recent_tag_attempts
                    if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
                ]
                tag_recent_incorrect = [
                    (a.incorrect_answers * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
                    for a in recent_tag_attempts
                    if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
                ]
                tag_recent_unanswered = [
                    (a.unanswered * 100.0 / (a.correct_answers + a.incorrect_answers + a.unanswered))
                    for a in recent_tag_attempts
                    if (a.correct_answers + a.incorrect_answers + a.unanswered) > 0
                ]

                quiz_stats_by_tag[tag] = {
                    "total_quizzes": len(related_quizzes),
                    "average_correct_answers_percentage": (
                        round(sum(tag_correct) / len(tag_correct), 2)
                        if tag_correct
                        else 0.0
                    ),
                    "average_incorrect_answers_percentage": (
                        round(sum(tag_incorrect) / len(tag_incorrect), 2)
                        if tag_incorrect
                        else 0.0
                    ),
                    "average_unanswered_percentage": (
                        round(sum(tag_unanswered) / len(tag_unanswered), 2)
                        if tag_unanswered
                        else 0.0
                    ),
                    "recent_attempts_data": {
                        "recent_attempts_average_correct": (
                            round(sum(tag_recent_correct) / len(tag_recent_correct), 2)
                            if tag_recent_correct
                            else 0.0
                        ),
                        "recent_attempts_average_incorrect": (
                            round(sum(tag_recent_incorrect) / len(tag_recent_incorrect), 2)
                            if tag_recent_incorrect
                            else 0.0
                        ),
                        "recent_attempts_average_unanswered": (
                            round(sum(tag_recent_unanswered) / len(tag_recent_unanswered), 2)
                            if tag_recent_unanswered
                            else 0.0
                        ),
                    },
                }

            graph_data = {
                "tags": list(quiz_stats_by_tag.keys()),
                "average_correct_answers_percentages": [
                    stats["average_correct_answers_percentage"]
                    for stats in quiz_stats_by_tag.values()
                ],
                "average_incorrect_answers_percentages": [
                    stats["average_incorrect_answers_percentage"]
                    for stats in quiz_stats_by_tag.values()
                ],
                "average_unanswered_percentages": [
                    stats["average_unanswered_percentage"]
                    for stats in quiz_stats_by_tag.values()
                ],
            }
            recent_attempts_graph_data = {
                "tags": list(quiz_stats_by_tag.keys()),
                "recent_attempts_average_correct": [
                    stats["recent_attempts_data"]["recent_attempts_average_correct"]
                    for stats in quiz_stats_by_tag.values()
                ],
                "recent_attempts_average_incorrect": [
                    stats["recent_attempts_data"]["recent_attempts_average_incorrect"]
                    for stats in quiz_stats_by_tag.values()
                ],
                "recent_attempts_average_unanswered": [
                    stats["recent_attempts_data"]["recent_attempts_average_unanswered"]
                    for stats in quiz_stats_by_tag.values()
                ],
            }

    return render_template(
        request,
        "practice-hub.html",
        flashcards=all_flashcards,
        quizzes=all_quizzes,
        saved_flashcards=len(all_flashcards),
        saved_quizzes=len(all_quizzes),
        overall_stats=overall_stats,
        quiz_stats_by_tag=quiz_stats_by_tag,
        graph_data=graph_data,
        recent_attempts_graph_data=recent_attempts_graph_data,
    )
