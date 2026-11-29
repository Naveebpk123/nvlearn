from datetime import datetime, timedelta, timezone
import time

from ai_service import MissingAPIKeyError
from .extensions import db, scheduler
from .models import Diagram, Flashcard, Note, Quiz, User
from .services.metadata_service import (
    get_meta_data,
    metadata_needs_ai,
    normalize_metadata,
)


def generate_meta_data(app):
    """Generate metadata for up to 5 pending notes per 10-minute interval."""
    try:
        with app.app_context():
            # First pass: backfill missing metadata IDs
            notes = db.session.scalars(
                db.select(Note).order_by(Note.id.desc())
            ).all()
            for note in notes:
                if (
                    isinstance(note.meta_data, dict)
                    and note.meta_data.get("id") != note.id
                ):
                    note.meta_data = normalize_metadata(note.meta_data, note.id)
            db.session.commit()

            # Process at most 5 pending notes per interval to stay within free-tier quotas
            user_cache = {}
            pending = []
            for n in notes:
                if not metadata_needs_ai(n.meta_data):
                    continue
                if n.user_id not in user_cache:
                    user_cache[n.user_id] = db.session.get(User, n.user_id)
                owner = user_cache[n.user_id]
                if owner is None:
                    continue
                if owner.auto_metadata_enabled is False:
                    continue
                has_key = bool(
                    owner.gemini_api_key_encrypted
                    or (owner.cf_account_id_encrypted and owner.cf_api_token_encrypted)
                )
                if not has_key:
                    continue
                pending.append((n.id, n.md_content, n.user_id))
                if len(pending) >= 5:
                    break
            if not pending:
                return

            db.session.close()

            for idx, (note_id, content, user_id) in enumerate(pending):
                if idx > 0:
                    time.sleep(3)

                owner = db.session.get(User, user_id)
                if not owner or not (
                    owner.gemini_api_key_encrypted
                    or (owner.cf_account_id_encrypted and owner.cf_api_token_encrypted)
                ):
                    continue
                # AI call runs outside any transaction
                try:
                    metadata = get_meta_data(content, user_id=user_id, user=owner)
                except MissingAPIKeyError:
                    continue
                if metadata == "error":
                    app.logger.warning(
                        "Metadata generation returned 'error' for note_id=%s. Skipping.",
                        note_id,
                    )
                    continue

                # Re-fetch in a fresh short transaction to save the result
                note = db.session.get(Note, note_id)
                if not note:
                    continue
                note.meta_data = normalize_metadata(metadata, note.id)
                db.session.commit()
                app.logger.info(
                    "Successfully generated metadata for note_id=%s.", note_id
                )
    except Exception:
        app.logger.exception(
            "Unhandled exception in generate_meta_data background job."
        )
        db.session.rollback()


def rollback_stale_diagrams(app):
    """Restore diagrams whose soft-delete grace period expired without confirmation."""
    try:
        with app.app_context():
            cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
            stale = db.session.scalars(
                db.select(Diagram).where(
                    Diagram.original_diagram_data.is_not(None),
                    Diagram.dirty_since.is_not(None),
                    Diagram.dirty_since < cutoff,
                )
            ).all()
            for d in stale:
                d.diagram_data = d.original_diagram_data
                d.original_diagram_data = None
                d.dirty_since = None
            if stale:
                db.session.commit()
                app.logger.info(
                    "[rollback_stale_diagrams] Rolled back %s diagram(s).", len(stale)
                )
    except Exception as e:
        db.session.rollback()
        app.logger.error("[rollback_stale_diagrams] Error: %s", e)


def delete_flashcards(app):
    """Delete the oldest unsaved flashcard set so temporary sets do not accumulate."""
    try:
        with app.app_context():
            oldest = db.session.scalars(
                db.select(Flashcard)
                .where(Flashcard.is_saved == False)  # noqa: E712
                .order_by(Flashcard.id.asc())
            ).first()
            if oldest:
                db.session.delete(oldest)
                db.session.commit()
                app.logger.info(
                    "Successfully deleted oldest unsaved flashcard (id=%s).", oldest.id
                )
    except Exception as e:
        app.logger.error("Failed to delete flashcard in background job: %s", e)
        db.session.rollback()


def delete_expired_quizzes(app):
    """Delete unsaved quizzes older than 5 hours."""
    try:
        with app.app_context():
            cutoff = datetime.now(timezone.utc) - timedelta(hours=5)
            deleted_count = db.session.execute(
                db.delete(Quiz).where(
                    Quiz.is_saved == False,  # noqa: E712
                    Quiz.created_at < cutoff,
                )
            ).rowcount
            db.session.commit()
            if deleted_count > 0:
                app.logger.info(
                    "Successfully deleted %s expired unsaved quiz(zes).", deleted_count
                )
    except Exception as e:
        app.logger.error("Failed to delete quizzes in background job: %s", e)
        db.session.rollback()


def start_scheduler(app):
    """Register background maintenance jobs and start APScheduler if not already running."""
    if scheduler.running:
        return
    scheduler.add_job(
        generate_meta_data, "interval", minutes=10,
        max_instances=1, coalesce=True, args=[app],
    )
    scheduler.add_job(
        delete_flashcards, "interval", minutes=10,
        max_instances=1, coalesce=True, args=[app],
    )
    scheduler.add_job(
        delete_expired_quizzes, "interval", hours=3,
        max_instances=1, coalesce=True, args=[app],
    )
    scheduler.add_job(
        rollback_stale_diagrams, "interval", minutes=30,
        max_instances=1, coalesce=True, args=[app],
    )
    scheduler.start()
    app.logger.info("Background scheduler started.")