"""Scheduled APScheduler jobs and FastAPI BackgroundTasks workers."""

from datetime import datetime, timedelta, timezone
import logging
import time

from sqlalchemy import delete, select

from ai_service import MissingAPIKeyError, user_has_role_configured
from vector_store import upsert_note_vector

from .core.context import current_db_var, current_user_var
from .core.database import SessionLocal
from .extensions import scheduler
from .models import Diagram, Flashcard, Note, Quiz, User
from .services.metadata_service import (
    get_meta_data,
    metadata_needs_ai,
    normalize_metadata,
)

logger = logging.getLogger(__name__)


def _resolve_session_factory(app_or_factory=None):
    """Extract a sessionmaker from a FastAPI app, callable factory, or default SessionLocal."""
    if app_or_factory is None:
        return SessionLocal
    state = getattr(app_or_factory, "state", None)
    if state is not None and getattr(state, "session_factory", None) is not None:
        return state.session_factory
    if callable(app_or_factory):
        return app_or_factory
    return SessionLocal


def run_post_save_note_tasks(
    note_id: int,
    user_id: int,
    *,
    session_factory=None,
    generate_metadata: bool = True,
    vector_upsert_fn=None,
) -> None:
    """FastAPI BackgroundTasks worker: generate AI metadata (if enabled) and upsert ChromaDB."""
    factory = _resolve_session_factory(session_factory)
    db = factory()
    db_token = current_db_var.set(db)
    user_token = current_user_var.set(None)
    try:
        note = db.get(Note, note_id)
        owner = db.get(User, user_id)
        if note is None or owner is None or note.user_id != owner.id or note.in_bin:
            return
        current_user_var.set(owner)

        if (
            generate_metadata
            and owner.auto_metadata_enabled is not False
            and user_has_role_configured(owner, "note")
        ):
            try:
                metadata = get_meta_data(note.md_content or "", user_id=owner.id, user=owner)
                note.meta_data = normalize_metadata(metadata, note.id)
                db.commit()
            except MissingAPIKeyError:
                pass
            except Exception:
                db.rollback()
                logger.exception(
                    "[run_post_save_note_tasks] Metadata generation failed for note_id=%s",
                    note_id,
                )
                note = db.get(Note, note_id)
                if note is None:
                    return

        upsert_fn = vector_upsert_fn or upsert_note_vector
        upsert_fn(note)
    except Exception:
        db.rollback()
        logger.exception(
            "[run_post_save_note_tasks] Failed for note_id=%s user_id=%s",
            note_id,
            user_id,
        )
    finally:
        current_user_var.reset(user_token)
        current_db_var.reset(db_token)
        db.close()


def generate_meta_data(app_or_factory=None):
    """Generate metadata for up to 5 pending notes per 10-minute interval."""
    factory = _resolve_session_factory(app_or_factory)
    db = factory()
    db_token = current_db_var.set(db)
    user_token = current_user_var.set(None)
    try:
        notes = db.scalars(select(Note).order_by(Note.id.desc())).all()
        for note in notes:
            if (
                isinstance(note.meta_data, dict)
                and note.meta_data.get("id") != note.id
            ):
                note.meta_data = normalize_metadata(note.meta_data, note.id)
        db.commit()

        user_cache = {}
        pending = []
        for n in notes:
            if not metadata_needs_ai(n.meta_data):
                continue
            if n.user_id not in user_cache:
                user_cache[n.user_id] = db.get(User, n.user_id)
            owner = user_cache[n.user_id]
            if owner is None:
                continue
            if owner.auto_metadata_enabled is False:
                continue
            if not user_has_role_configured(owner, "note"):
                continue
            pending.append((n.id, n.md_content, n.user_id))
            if len(pending) >= 5:
                break
        if not pending:
            return

        db.close()

        for idx, (note_id, content, user_id) in enumerate(pending):
            if idx > 0:
                time.sleep(3)

            owner = db.get(User, user_id)
            if not owner or not user_has_role_configured(owner, "note"):
                continue
            current_user_var.set(owner)
            try:
                metadata = get_meta_data(content, user_id=user_id, user=owner)
            except MissingAPIKeyError:
                continue
            if metadata == "error":
                logger.warning(
                    "Metadata generation returned 'error' for note_id=%s. Skipping.",
                    note_id,
                )
                continue

            note = db.get(Note, note_id)
            if not note:
                continue
            note.meta_data = normalize_metadata(metadata, note.id)
            db.commit()
            logger.info("Successfully generated metadata for note_id=%s.", note_id)
    except Exception:
        logger.exception("Unhandled exception in generate_meta_data background job.")
        db.rollback()
    finally:
        current_user_var.reset(user_token)
        current_db_var.reset(db_token)
        db.close()


def rollback_stale_diagrams(app_or_factory=None):
    """Restore diagrams whose soft-delete grace period expired without confirmation."""
    factory = _resolve_session_factory(app_or_factory)
    db = factory()
    try:
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
        stale = db.scalars(
            select(Diagram).where(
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
            db.commit()
            logger.info(
                "[rollback_stale_diagrams] Rolled back %s diagram(s).", len(stale)
            )
    except Exception as e:
        db.rollback()
        logger.error("[rollback_stale_diagrams] Error: %s", e)
    finally:
        db.close()


def delete_flashcards(app_or_factory=None):
    """Delete the oldest unsaved flashcard set so temporary sets do not accumulate."""
    factory = _resolve_session_factory(app_or_factory)
    db = factory()
    try:
        oldest = db.scalars(
            select(Flashcard)
            .where(Flashcard.is_saved == False)  # noqa: E712
            .order_by(Flashcard.id.asc())
        ).first()
        if oldest:
            db.delete(oldest)
            db.commit()
            logger.info(
                "Successfully deleted oldest unsaved flashcard (id=%s).", oldest.id
            )
    except Exception as e:
        logger.error("Failed to delete flashcard in background job: %s", e)
        db.rollback()
    finally:
        db.close()


def delete_expired_quizzes(app_or_factory=None):
    """Delete unsaved quizzes older than 5 hours."""
    factory = _resolve_session_factory(app_or_factory)
    db = factory()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=5)
        deleted_count = db.execute(
            delete(Quiz).where(
                Quiz.is_saved == False,  # noqa: E712
                Quiz.created_at < cutoff,
            )
        ).rowcount
        db.commit()
        if deleted_count > 0:
            logger.info(
                "Successfully deleted %s expired unsaved quiz(zes).", deleted_count
            )
    except Exception as e:
        logger.error("Failed to delete quizzes in background job: %s", e)
        db.rollback()
    finally:
        db.close()


def start_scheduler(app=None):
    """Register background maintenance jobs and start APScheduler if not already running."""
    if scheduler.running:
        return
    factory = _resolve_session_factory(app)
    scheduler.add_job(
        generate_meta_data, "interval", minutes=10,
        max_instances=1, coalesce=True, args=[factory],
    )
    scheduler.add_job(
        delete_flashcards, "interval", minutes=10,
        max_instances=1, coalesce=True, args=[factory],
    )
    scheduler.add_job(
        delete_expired_quizzes, "interval", hours=3,
        max_instances=1, coalesce=True, args=[factory],
    )
    scheduler.add_job(
        rollback_stale_diagrams, "interval", minutes=30,
        max_instances=1, coalesce=True, args=[factory],
    )
    scheduler.start()
    logger.info("Background scheduler started.")


def stop_scheduler():
    """Shut down APScheduler cleanly during application shutdown."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Background scheduler stopped.")
