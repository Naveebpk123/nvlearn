"""Document and camera image upload routes using asyncio.to_thread and BackgroundTasks."""

import asyncio
import base64
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ai_service import MissingAPIKeyError
from utils import md_to_html
from vector_store import upsert_note_vector

from ..core.auth import require_user
from ..core.database import get_db
from ..jobs import run_post_save_note_tasks
from ..models import Diagram, Note, User
from ..services.extraction_service import (
    Region,
    extract_docx_regions,
    extract_images_regions,
    extract_pdf_regions,
)
from ..services.metadata_service import get_meta_data, normalize_metadata  # noqa: F401
from ..services.note_service import format_note_content

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_IMAGE_UPLOAD_BYTES = 50 * 1024 * 1024


def _to_data_url(b_data: bytes, m_type: str) -> str:
    """Encode raw bytes and MIME type into a base64 data URL."""
    encoded = base64.b64encode(b_data).decode("ascii")
    return f"data:{m_type or 'image/png'};base64,{encoded}"


def _build_and_save_regions_note(
    regions: list[Region],
    title: str,
    user_id: int,
    db: Session,
) -> Note:
    """Format regions via Note & Study Engine and persist Note + Diagram rows immediately."""
    note = Note(
        title=title,
        md_content="[Placeholder]",
        html_content="<p>[Placeholder]</p>",
        in_bin=False,
        user_id=user_id,
        meta_data=normalize_metadata({"tags": [], "summary": ""}),
    )
    db.add(note)
    db.flush()

    parts: list[str] = []
    for region in regions:
        if region.kind == "diagram" and region.image_bytes:
            diagram = Diagram(
                diagram_data=_to_data_url(region.image_bytes, "image/png"),
                user_id=user_id,
                note_id=note.id,
            )
            db.add(diagram)
            db.flush()
            parts.append(f"![Diagram](/diagram_image/{diagram.id}.png)")
        elif region.kind == "text" and region.text and region.text.strip():
            parts.append(region.text.strip())

    raw_md = "\n\n".join(parts) if parts else "Uploaded file"
    final_md = format_note_content(raw_md, user_id)

    note.md_content = final_md
    note.html_content = md_to_html(final_md)
    note.meta_data = normalize_metadata({"tags": [], "summary": ""}, note.id)
    db.commit()
    return note


@router.post("/upload_note_file", name="upload_note_file")
async def upload_note_file(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
    files: list[UploadFile] = File(default=[]),
    file: Optional[UploadFile] = File(default=None),
):
    """Extract markdown/text and inline diagrams from uploaded files and index asynchronously."""
    valid_files = [f for f in files if f and f.filename]
    if not valid_files and file and file.filename:
        valid_files = [file]

    if not valid_files:
        return JSONResponse(
            {"status": "error", "message": "No file provided."}, status_code=400
        )

    image_exts = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

    def _is_image(f: UploadFile) -> bool:
        ct = f.content_type or ""
        return ct.startswith("image/") or Path(f.filename or "").suffix.lower() in image_exts

    if len(valid_files) > 1 and not all(_is_image(f) for f in valid_files):
        return JSONResponse(
            {"status": "error", "message": "Multi-file upload only supports images."},
            status_code=400,
        )

    session_factory = getattr(request.app.state, "session_factory", None)

    try:
        if all(_is_image(f) for f in valid_files):
            raw_images = []
            for f in valid_files:
                data = await f.read()
                if data:
                    raw_images.append(data)
            if not raw_images:
                return JSONResponse(
                    {"status": "error", "message": "The selected file is empty."},
                    status_code=400,
                )

            total_bytes = sum(len(b) for b in raw_images)
            if total_bytes > MAX_IMAGE_UPLOAD_BYTES:
                return JSONResponse(
                    {
                        "status": "error",
                        "message": "Total image upload size exceeds the 50 MB limit.",
                    },
                    status_code=400,
                )

            title = (valid_files[0].filename or "Camera note")[:20]

            def _extract_and_format_images():
                regions = extract_images_regions(raw_images)
                return _build_and_save_regions_note(regions, title, current_user.id, db)

            note = await asyncio.to_thread(_extract_and_format_images)
            background_tasks.add_task(
                run_post_save_note_tasks,
                note.id,
                current_user.id,
                session_factory=session_factory,
                generate_metadata=True,
                vector_upsert_fn=upsert_note_vector,
            )
            return JSONResponse(
                {
                    "status": "success",
                    "note_id": note.id,
                    "md_content": note.md_content,
                }
            )

        upload = valid_files[0]
        filename = upload.filename or "Uploaded note"
        title = filename[:20]
        mimetype = upload.content_type or ""
        extension = Path(filename).suffix.lower()
        file_bytes = await upload.read()

        if not file_bytes:
            return JSONResponse(
                {"status": "error", "message": "The selected file is empty."},
                status_code=400,
            )

        audio_video_extensions = {
            ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".mp4",
            ".mov", ".avi", ".mkv", ".webm",
        }
        if (
            extension in audio_video_extensions
            or mimetype.startswith("audio/")
            or mimetype.startswith("video/")
        ):
            return JSONResponse(
                {
                    "status": "error",
                    "message": "Audio and video files are not allowed.",
                },
                status_code=400,
            )

        if extension in {".md", ".txt", ".doc"} or mimetype.startswith("text/"):
            text_content = file_bytes.decode("utf-8", errors="replace")
            placeholder_meta = normalize_metadata({"tags": [], "summary": ""})
            note = Note(
                title=title,
                md_content=text_content,
                html_content=md_to_html(text_content),
                in_bin=False,
                user_id=current_user.id,
                meta_data=placeholder_meta,
            )
            db.add(note)
            db.flush()
            note.meta_data = normalize_metadata(placeholder_meta, note.id)
            db.commit()
            background_tasks.add_task(
                run_post_save_note_tasks,
                note.id,
                current_user.id,
                session_factory=session_factory,
                generate_metadata=True,
                vector_upsert_fn=upsert_note_vector,
            )
            return JSONResponse({"status": "success", "note_id": note.id})

        if extension == ".pdf":
            def _extract_pdf_and_save():
                regions = extract_pdf_regions(file_bytes)
                return _build_and_save_regions_note(regions, title, current_user.id, db)

            note = await asyncio.to_thread(_extract_pdf_and_save)
        elif extension == ".docx":
            def _extract_docx_and_save():
                regions = extract_docx_regions(file_bytes)
                return _build_and_save_regions_note(regions, title, current_user.id, db)

            note = await asyncio.to_thread(_extract_docx_and_save)
        else:
            return JSONResponse(
                {"status": "error", "message": "Unsupported file type."},
                status_code=400,
            )

        background_tasks.add_task(
            run_post_save_note_tasks,
            note.id,
            current_user.id,
            session_factory=session_factory,
            generate_metadata=True,
            vector_upsert_fn=upsert_note_vector,
        )
        return JSONResponse(
            {
                "status": "success",
                "note_id": note.id,
                "md_content": note.md_content,
            }
        )

    except MissingAPIKeyError as e:
        db.rollback()
        return JSONResponse(
            {"status": "error", "message": str(e), "redirect": "/settings#ai"},
            status_code=400,
        )

    except Exception as e:
        db.rollback()
        logger.exception("[upload_note_file] Error: %s", e)
        return JSONResponse(
            {
                "status": "error",
                "message": "Something went wrong while processing your upload. Please try again.",
            },
            status_code=500,
        )
