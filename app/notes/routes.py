"""Notes CRUD, bin management, search, and Mermaid persistence routes."""

import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from utils import md_to_html
from vector_store import delete_note_vector, upsert_note_vector

from ..config import Config
from ..core.auth import require_user
from ..core.csrf import require_csrf
from ..core.database import get_db
from ..core.flash import flash
from ..core.templates import render_template
from ..jobs import run_post_save_note_tasks
from ..models import Diagram, Note, User
from ..services.diagram_service import associate_diagrams_with_note
from ..services.metadata_service import get_meta_data, normalize_metadata  # noqa: F401
from ..services.note_service import get_keyword_and_vector_matched_notes

logger = logging.getLogger(__name__)
router = APIRouter()


def _session_factory_for(request: Request):
    return getattr(request.app.state, "session_factory", None)


@router.get("/notes", response_class=HTMLResponse, name="notes")
def notes(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the current user's active (non-binned) notes, with extracted filter tags."""
    try:
        user_notes = db.scalars(
            select(Note)
            .where(Note.in_bin != True)  # noqa: E712
            .where(Note.user_id == current_user.id)
        ).all()
    except SQLAlchemyError as e:
        logger.error("[notes] DB error for user_id=%s: %s", current_user.id, e)
        flash(request, "An error occurred while fetching your notes. Please retry.", "error")
        user_notes = []

    main_tags, extra_tags = [], []
    if len(user_notes) > 1:
        tag_counts: dict[str, int] = {}
        for note in user_notes:
            metadata = note.meta_data if isinstance(note.meta_data, dict) else {}
            for tag in metadata.get("tags", []):
                if isinstance(tag, str) and tag.strip():
                    clean = tag.strip()
                    if clean.lower() != "error":
                        tag_counts[clean] = tag_counts.get(clean, 0) + 1
        sorted_tags = [
            t for t, _ in sorted(tag_counts.items(), key=lambda x: (-x[1], x[0].lower()))
        ]
        main_tags = [
            t
            for t in sorted_tags
            if tag_counts[t] > 2 or t.lower() in Config.DEFAULT_TAGS
        ]
        for tag in sorted_tags:
            if len(main_tags) >= 8:
                break
            if tag not in main_tags:
                main_tags.append(tag)
        extra_tags = [t for t in sorted_tags if t not in main_tags]

    return render_template(
        request,
        "notes.html",
        notes=user_notes,
        main_tags=main_tags if len(user_notes) > 1 else [],
        extra_tags=extra_tags if len(user_notes) > 1 else [],
    )


@router.get("/add_note", response_class=HTMLResponse, name="add_note")
def add_note_page(
    request: Request,
    current_user: User = Depends(require_user),
):
    """Render the new note editor form."""
    return render_template(request, "add_note.html", errors={}, form_data={})


@router.post("/add_note", response_class=HTMLResponse, name="add_note")
def add_note_submit(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
    csrf_token: Optional[str] = Form(default=None),
    title: str = Form(default=""),
    content: str = Form(default=""),
    html_content: Optional[str] = Form(default=None),
    draft_diagram_ids: Optional[str] = Form(default=None),
):
    """Create a new note immediately and queue metadata + ChromaDB indexing via BackgroundTasks."""
    require_csrf(request, csrf_token)
    clean_title = title.strip()
    errors: dict[str, str] = {}
    if not clean_title:
        errors["title"] = "This field is required."
    elif len(clean_title) < 4 or len(clean_title) > 30:
        errors["title"] = "Field must be between 4 and 30 characters long."
    if not content or not content.strip():
        errors["content"] = "This field is required."

    if errors:
        return render_template(
            request,
            "add_note.html",
            errors=errors,
            form_data={"title": title, "content": content},
        )

    try:
        placeholder_meta = normalize_metadata({"tags": [], "summary": ""})
        note = Note(
            title=clean_title,
            md_content=content,
            html_content=html_content if html_content is not None else md_to_html(content),
            in_bin=False,
            user_id=current_user.id,
            meta_data=placeholder_meta,
        )
        db.add(note)
        db.flush()
        note.meta_data = normalize_metadata(placeholder_meta, note.id)
        db.commit()
        associate_diagrams_with_note(note, draft_diagram_ids=draft_diagram_ids, db=db)

        background_tasks.add_task(
            run_post_save_note_tasks,
            note.id,
            current_user.id,
            session_factory=_session_factory_for(request),
            generate_metadata=True,
            vector_upsert_fn=upsert_note_vector,
        )
        flash(request, "Note created successfully", "success")
        return RedirectResponse(url="/notes", status_code=303)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[add_note] DB error for user_id=%s: %s", current_user.id, e)
        flash(request, "Failed to create note due to a database error. Try again.", "error")
        return render_template(
            request,
            "add_note.html",
            errors={},
            form_data={"title": title, "content": content},
        )


@router.get("/edit/{note_id}", response_class=HTMLResponse, name="edit_note")
def edit_note_page(
    note_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the note editor after rolling back any uncommitted dirty diagram edits."""
    try:
        note = db.get(Note, note_id)
        if not note or note.user_id != current_user.id:
            flash(request, "Note not found.", "error")
            return RedirectResponse(url="/notes", status_code=303)
    except SQLAlchemyError as e:
        logger.error("[edit_note] DB error: %s", e)
        flash(request, "Error pulling note transaction records.", "error")
        return RedirectResponse(url="/notes", status_code=303)

    dirty_diagrams = db.scalars(
        select(Diagram).where(
            Diagram.note_id == note.id,
            Diagram.original_diagram_data.is_not(None),
        )
    ).all()
    if dirty_diagrams:
        for d in dirty_diagrams:
            d.diagram_data = d.original_diagram_data
            d.original_diagram_data = None
            d.dirty_since = None
        db.commit()

    return render_template(
        request,
        "edit_note.html",
        note=note,
        content=note.md_content or "",
        errors={},
    )


@router.post("/edit/{note_id}", response_class=HTMLResponse, name="edit_note")
def edit_note_submit(
    note_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
    csrf_token: Optional[str] = Form(default=None),
    content: str = Form(default=""),
    html_content: Optional[str] = Form(default=None),
    draft_diagram_ids: Optional[str] = Form(default=None),
):
    """Persist note edits immediately and schedule background metadata + vector refresh."""
    require_csrf(request, csrf_token)
    try:
        note = db.get(Note, note_id)
        if not note or note.user_id != current_user.id:
            flash(request, "Note not found.", "error")
            return RedirectResponse(url="/notes", status_code=303)
    except SQLAlchemyError as e:
        logger.error("[edit_note] DB error: %s", e)
        flash(request, "Error pulling note transaction records.", "error")
        return RedirectResponse(url="/notes", status_code=303)

    if not content or not content.strip():
        return render_template(
            request,
            "edit_note.html",
            note=note,
            content=content,
            errors={"content": "This field is required."},
        )

    try:
        content_changed = content != note.md_content
        note.md_content = content
        note.html_content = (
            html_content if html_content is not None else md_to_html(content)
        )
        db.commit()
        associate_diagrams_with_note(note, draft_diagram_ids=draft_diagram_ids, db=db)

        background_tasks.add_task(
            run_post_save_note_tasks,
            note.id,
            current_user.id,
            session_factory=_session_factory_for(request),
            generate_metadata=content_changed,
            vector_upsert_fn=upsert_note_vector,
        )
        flash(request, "Changes saved successfully!", "success")
        return RedirectResponse(url="/notes", status_code=303)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[edit_note] DB error: %s", e)
        flash(request, "Could not update changes. Please check parameters.", "error")
        return render_template(
            request, "edit_note.html", note=note, content=content, errors={}
        )


@router.post("/move_to_bin/{note_id}", name="move_to_bin")
def move_to_bin(
    note_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Soft-delete an owned note by moving it to the bin and removing its vector index."""
    try:
        note = db.get(Note, note_id)
        if note and note.user_id == current_user.id:
            note.in_bin = True
            db.commit()
            delete_note_vector(note.id, note.user_id)
            return JSONResponse(["Note moved to bin", "success"])
        return JSONResponse(["Note not found", "error"])
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[move_to_bin] DB error: %s", e)
        return JSONResponse(["Could not move note to bin", "error"])


@router.get("/note-bin", response_class=HTMLResponse, name="note_bin")
def note_bin(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the current user's binned notes."""
    try:
        binned = db.scalars(
            select(Note)
            .where(Note.in_bin == True)  # noqa: E712
            .where(Note.user_id == current_user.id)
        ).all()
    except SQLAlchemyError as e:
        logger.error("[note_bin] DB error: %s", e)
        flash(request, "Error checking database trash allocations.", "error")
        binned = []
    return render_template(request, "bin.html", notes=binned)


@router.post("/delete/{note_id}", name="delete")
def delete(
    note_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Permanently delete an owned note (and its vector entry) from the database."""
    try:
        note = db.get(Note, note_id)
        if note and note.user_id == current_user.id:
            user_id = note.user_id
            diagrams = db.scalars(
                select(Diagram).where(Diagram.note_id == note.id)
            ).all()
            for d in diagrams:
                db.delete(d)
            db.delete(note)
            db.commit()
            delete_note_vector(note_id, user_id)
            return JSONResponse(["Note permanently deleted", "success"])
        return JSONResponse(["Note not found", "error"])
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[delete] DB error: %s", e)
        return JSONResponse(["Failed to delete note", "error"])


@router.post("/restore/{note_id}", name="restore")
def restore(
    note_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Restore an owned note from the bin and re-index it in ChromaDB."""
    try:
        note = db.get(Note, note_id)
        if note and note.user_id == current_user.id:
            note.in_bin = False
            db.commit()
            upsert_note_vector(note)
            return JSONResponse(["Note restored", "success"])
        return JSONResponse(["Note not found.", "error"])
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[restore] DB error: %s", e)
        return JSONResponse(["Failed to restore note.", "error"])


@router.get("/search/{query:path}", name="search")
def search(
    query: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Return JSON note matches for the live search bar using keyword + vector search."""
    cleaned = query.strip()
    if not cleaned:
        return JSONResponse({"results": []})
    try:
        matched = get_keyword_and_vector_matched_notes(
            cleaned, current_user.id, db=db
        )
        return JSONResponse(
            {"results": [{"id": n.id, "title": n.title} for n in matched]}
        )
    except SQLAlchemyError as e:
        logger.error("[search] DB error: %s", e)
        return JSONResponse({"results": []})


@router.get("/search-results/{query:path}", response_class=HTMLResponse, name="search_results")
def search_results(
    query: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Render the full search results page for a query."""
    cleaned = query.strip()
    if not cleaned:
        return render_template(request, "search-results.html", query=cleaned, notes=[])
    try:
        matched = get_keyword_and_vector_matched_notes(
            cleaned, current_user.id, db=db
        )
    except SQLAlchemyError as e:
        logger.error("[search_results] DB error: %s", e)
        matched = []
    return render_template(request, "search-results.html", query=cleaned, notes=matched)


@router.post("/save_mermaid_notes", name="save_mermaid_notes")
async def save_mermaid_notes(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Persist client-rendered Mermaid diagram markdown/HTML into owned notes."""
    try:
        data = await request.json()
        if isinstance(data, dict):
            items = [data]
        elif isinstance(data, list):
            items = data
        else:
            return JSONResponse(
                {"status": "error", "message": "Expected a JSON object or array."},
                status_code=400,
            )

        updated_note_ids = []
        for item in items:
            note_id = item.get("note_id")
            replaced_md_content = item.get("replaced_md_content")

            if not note_id or not replaced_md_content:
                return JSONResponse(
                    {
                        "status": "error",
                        "message": "Missing note_id or replaced_md_content",
                    },
                    status_code=400,
                )

            note = db.get(Note, note_id)
            if not note or note.user_id != current_user.id:
                return JSONResponse(
                    {"status": "error", "message": "Note not found or unauthorized"},
                    status_code=404,
                )

            note.md_content = replaced_md_content
            note.html_content = md_to_html(replaced_md_content)
            note.mermaid_needs_conversion = False
            associate_diagrams_with_note(note, db=db)
            db.commit()
            updated_note_ids.append(note.id)

        for nid in updated_note_ids:
            background_tasks.add_task(
                run_post_save_note_tasks,
                nid,
                current_user.id,
                session_factory=_session_factory_for(request),
                generate_metadata=False,
                vector_upsert_fn=upsert_note_vector,
            )

        return JSONResponse(
            {"status": "success", "message": "Mermaid content saved successfully"},
            status_code=200,
        )
    except SQLAlchemyError as e:
        db.rollback()
        logger.error("[save_mermaid_notes] DB error: %s", e)
        return JSONResponse(
            {"status": "error", "message": "Database error occurred"}, status_code=500
        )


@router.post("/mark_mermaid_pending", name="mark_mermaid_pending")
async def mark_mermaid_pending(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Flag owned notes as needing client-side Mermaid conversion."""
    try:
        try:
            data = await request.json()
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        for note_id in data.get("note_ids", []):
            note = db.get(Note, int(note_id))
            if note and note.user_id == current_user.id:
                note.mermaid_needs_conversion = True
        db.commit()
        return JSONResponse({"status": "success"})
    except Exception as e:
        db.rollback()
        logger.exception("[mark_mermaid_pending] Error: %s", e)
        return JSONResponse(
            {
                "status": "error",
                "message": "Something went wrong while processing your request. Please try again.",
            },
            status_code=500,
        )


@router.get("/get_pending_mermaid_notes", name="pending_mermaid_notes")
def pending_mermaid_notes(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Return JSON list of owned notes whose Mermaid blocks still need client conversion."""
    try:
        pending_rows = db.scalars(
            select(Note).where(
                Note.user_id == current_user.id,
                Note.in_bin != True,  # noqa: E712
                Note.mermaid_needs_conversion == True,  # noqa: E712
            )
        ).all()
        pending = [{"note_id": n.id, "md_content": n.md_content} for n in pending_rows]
        return JSONResponse({"status": "success", "pending_notes": pending})
    except Exception as e:
        logger.error("[pending_mermaid_notes] Error: %s", e)
        return JSONResponse({"status": "error", "pending_notes": []})
