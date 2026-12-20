"""Document and camera image upload routes using asyncio.to_thread and BackgroundTasks."""

import asyncio
import base64
import json
import logging
from pathlib import Path
import re
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from ai_service import AICancelledError, AITimeoutError, MissingAPIKeyError, _get_user_ai_timeout
from utils import md_to_html
from vector_store import upsert_note_vector

from ..core.ai_cancel import register_request, unregister_request
from ..core.auth import require_user
from ..core.context import current_db_var, current_user_var
from ..core.database import SessionLocal, get_db
from ..core.rate_limit import enforce_limit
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


def _prepare_regions_markdown(regions: list[Region]) -> tuple[str, list[tuple[int, bytes]]]:
    """Stage diagram bytes in memory with temporary IDs and assemble raw markdown."""
    staged_diagrams: list[tuple[int, bytes]] = []
    parts: list[str] = []
    for region in regions:
        if region.kind == "diagram" and region.image_bytes:
            temp_id = len(staged_diagrams) + 1
            staged_diagrams.append((temp_id, region.image_bytes))
            parts.append(f"![Diagram](/diagram_image/{temp_id}.png)")
        elif region.kind == "text" and region.text and region.text.strip():
            parts.append(region.text.strip())
    raw_md = "\n\n".join(parts) if parts else "Uploaded file"
    return raw_md, staged_diagrams


def _commit_staged_regions_note(
    final_md: str,
    staged_diagrams: list[tuple[int, bytes]],
    title: str,
    user_id: int,
    db: Session,
) -> Note:
    """Persist Note and staged Diagram rows atomically after all AI steps succeed."""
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

    id_map: dict[int, int] = {}
    for temp_id, img_bytes in staged_diagrams:
        diagram = Diagram(
            diagram_data=_to_data_url(img_bytes, "image/png"),
            user_id=user_id,
            note_id=note.id,
        )
        db.add(diagram)
        db.flush()
        id_map[temp_id] = diagram.id

    if id_map:
        final_md = re.sub(
            r"/diagram_image/(\d+)\.png",
            lambda m: f"/diagram_image/{id_map.get(int(m.group(1)), int(m.group(1)))}.png",
            final_md,
        )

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
    enforce_limit(
        f"upload:user:{current_user.id}",
        5,
        60,
        "You're sending requests too quickly. Please wait {retry_after} seconds and try again.",
    )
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

    session_factory = getattr(request.app.state, "session_factory", None) or SessionLocal
    request_id = request.headers.get("X-AI-Request-Id") or ""
    wants_ndjson = "application/x-ndjson" in (request.headers.get("accept") or "").lower()
    user_id = current_user.id
    timeout_s = _get_user_ai_timeout(current_user)

    def _ndjson_line(obj: dict) -> str:
        return json.dumps(obj) + "\n"

    def _timeout_msg() -> str:
        return (
            f"Upload timed out (over {timeout_s}s). "
            "No note was created — please try again or increase AI Response Timeout in Settings."
        )

    # Validate & read upload payload before starting stream/pipeline
    extract_fn = None
    title = "Uploaded note"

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
        extract_fn = lambda: extract_images_regions(raw_images)  # noqa: E731
    else:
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
            payload = {"status": "success", "note_id": note.id}
            if wants_ndjson:
                return StreamingResponse(
                    iter([_ndjson_line({"type": "result", "payload": payload})]),
                    media_type="application/x-ndjson",
                    background=background_tasks,
                )
            return JSONResponse(payload)

        if extension == ".pdf":
            extract_fn = lambda: extract_pdf_regions(file_bytes)  # noqa: E731
        elif extension == ".docx":
            extract_fn = lambda: extract_docx_regions(file_bytes)  # noqa: E731
        else:
            return JSONResponse(
                {"status": "error", "message": "Unsupported file type."},
                status_code=400,
            )

    async def _run_upload_pipeline(active_db: Session, cancel_event):
        current_step = "extract_regions"
        try:
            if cancel_event.is_set() or await request.is_disconnected():
                raise AICancelledError("Upload cancelled.")

            yield {
                "type": "action_start",
                "action": "extract_regions",
                "label": "Extracting text & diagrams...",
            }
            regions = await asyncio.to_thread(extract_fn)

            if cancel_event.is_set() or await request.is_disconnected():
                raise AICancelledError("Upload cancelled.")

            raw_md, staged_diagrams = _prepare_regions_markdown(regions)

            current_step = "format_note"
            yield {
                "type": "action_start",
                "action": "format_note",
                "label": "Formatting note...",
            }
            final_md = await asyncio.to_thread(format_note_content, raw_md, user_id)

            if cancel_event.is_set() or await request.is_disconnected():
                raise AICancelledError("Upload cancelled.")

            note = _commit_staged_regions_note(
                final_md, staged_diagrams, title, user_id, active_db
            )
            background_tasks.add_task(
                run_post_save_note_tasks,
                note.id,
                user_id,
                session_factory=session_factory,
                generate_metadata=True,
                vector_upsert_fn=upsert_note_vector,
            )
            yield {
                "type": "result",
                "payload": {
                    "status": "success",
                    "note_id": note.id,
                    "md_content": note.md_content,
                },
            }
        except AITimeoutError:
            active_db.rollback()
            yield {
                "type": "error",
                "status": 504,
                "action": current_step,
                "saved": False,
                "message": _timeout_msg(),
            }
        except AICancelledError:
            active_db.rollback()
            yield {
                "type": "error",
                "status": 499,
                "action": current_step,
                "saved": False,
                "message": "Upload was cancelled. No note was created.",
            }
        except MissingAPIKeyError as e:
            active_db.rollback()
            yield {
                "type": "error",
                "status": 400,
                "action": current_step,
                "saved": False,
                "redirect": "/settings#ai",
                "message": str(e),
            }
        except Exception as e:
            active_db.rollback()
            logger.exception("[upload_note_file] Error: %s", e)
            yield {
                "type": "error",
                "status": 500,
                "action": current_step,
                "saved": False,
                "message": "Something went wrong while processing your upload. Please try again.",
            }

    cancel_event = register_request(user_id, request_id)
    if wants_ndjson:
        async def _upload_ndjson_stream():
            stream_db = session_factory()
            db_token = current_db_var.set(stream_db)
            user_token = current_user_var.set(None)
            try:
                stream_user = stream_db.get(User, user_id)
                if stream_user is not None:
                    current_user_var.set(stream_user)
                async for evt in _run_upload_pipeline(stream_db, cancel_event):
                    yield _ndjson_line(evt)
            finally:
                unregister_request(user_id, request_id)
                current_user_var.reset(user_token)
                current_db_var.reset(db_token)
                stream_db.close()

        return StreamingResponse(
            _upload_ndjson_stream(),
            media_type="application/x-ndjson",
            background=background_tasks,
        )

    try:
        result_payload = None
        error_evt = None
        async for evt in _run_upload_pipeline(db, cancel_event):
            if evt.get("type") == "result":
                result_payload = evt["payload"]
            elif evt.get("type") == "error":
                error_evt = evt

        if error_evt is not None:
            resp_body = {"status": "error", "message": error_evt["message"]}
            if error_evt.get("redirect"):
                resp_body["redirect"] = error_evt["redirect"]
            return JSONResponse(resp_body, status_code=int(error_evt.get("status") or 500))

        return JSONResponse(result_payload or {"status": "error"}, status_code=200)
    finally:
        unregister_request(user_id, request_id)
