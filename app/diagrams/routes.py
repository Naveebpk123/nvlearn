"""Diagram PNG serving, Draw.io xmlpng save/restore, and draft cleanup routes."""

import base64
from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..core.auth import require_user
from ..core.database import get_db
from ..models import Diagram, User

logger = logging.getLogger(__name__)
router = APIRouter()


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@router.post("/save_diagram", name="save_diagram")
async def save_diagram(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Create or update a Diagram row (backing up original data on first edit)."""
    try:
        data = await _json_body(request)
        diagram_id = data.get("id")
        img_data = (
            data.get("img_data")
            or data.get("diagram_data")
            or data.get("image_data")
        )
        if not img_data:
            return JSONResponse(
                {"status": "error", "message": "Missing image data"}, status_code=400
            )

        diagram = None
        if diagram_id:
            try:
                diagram = db.get(Diagram, int(diagram_id))
            except (ValueError, TypeError):
                diagram = None

        if diagram and diagram.user_id == current_user.id:
            if diagram.note_id is not None and diagram.original_diagram_data is None:
                diagram.original_diagram_data = diagram.diagram_data
                diagram.dirty_since = datetime.now(timezone.utc).replace(tzinfo=None)
            diagram.diagram_data = img_data
            is_dirty = diagram.original_diagram_data is not None
        else:
            diagram = Diagram(diagram_data=img_data, user_id=current_user.id)
            db.add(diagram)
            db.flush()
            is_dirty = False

        db.commit()
        return JSONResponse(
            {
                "status": "success",
                "id": diagram.id,
                "img_url": f"/diagram_image/{diagram.id}.png",
                "img_data": diagram.diagram_data,
                "dirty": is_dirty,
            }
        )
    except Exception as e:
        db.rollback()
        logger.error("[save_diagram] Failed for user_id=%s: %s", current_user.id, e)
        return JSONResponse(
            {"status": "error", "message": "Failed to save diagram."}, status_code=500
        )


@router.post("/restore_diagrams", name="restore_diagrams")
async def restore_diagrams(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Restore diagrams from their pre-edit backup when a note edit is discarded."""
    ids = (await _json_body(request)).get("diagram_ids", [])
    for d_id in ids:
        d = db.get(Diagram, int(d_id))
        if (
            d
            and d.user_id == current_user.id
            and d.original_diagram_data is not None
        ):
            d.diagram_data = d.original_diagram_data
            d.original_diagram_data = None
            d.dirty_since = None
    db.commit()
    return JSONResponse({"status": "success"})


@router.get("/diagram_image/{diagram_id}.png", name="get_diagram_image")
def get_diagram_image(diagram_id: int, db: Session = Depends(get_db)):
    """Serve the PNG image for a diagram, or 404 if missing or invalid."""
    try:
        diagram = db.get(Diagram, diagram_id)
        if not diagram or not diagram.diagram_data:
            raise HTTPException(status_code=404, detail="Diagram not found")
        raw_data = diagram.diagram_data
        if "," in raw_data:
            base64_str = raw_data.split(",", 1)[1]
        else:
            base64_str = raw_data
        base64_str = base64_str.replace(" ", "+")
        missing_padding = len(base64_str) % 4
        if missing_padding:
            base64_str += "=" * (4 - missing_padding)
        image_bytes = base64.b64decode(base64_str)
        return Response(
            content=image_bytes,
            media_type="image/png",
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("[get_diagram_image] Failed for diagram_id=%s: %s", diagram_id, e)
        raise HTTPException(status_code=404, detail="Diagram not found")


@router.get("/diagram_data/{diagram_id}", name="get_diagram_data")
def get_diagram_data(
    diagram_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Return the Draw.io xmlpng data URI for an owned diagram."""
    try:
        diagram = db.get(Diagram, diagram_id)
        if not diagram or diagram.user_id != current_user.id:
            return JSONResponse(
                {"status": "error", "message": "Diagram not found"}, status_code=404
            )
        return JSONResponse(
            {
                "status": "success",
                "id": diagram.id,
                "diagram_data": diagram.diagram_data,
            }
        )
    except Exception as e:
        logger.exception("[get_diagram_data] Error for diagram_id=%s: %s", diagram_id, e)
        return JSONResponse(
            {
                "status": "error",
                "message": "Something went wrong while processing your request. Please try again.",
            },
            status_code=500,
        )


@router.post("/cleanup_draft_diagrams", name="cleanup_draft_diagrams")
async def cleanup_draft_diagrams(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user),
):
    """Delete unattached draft diagrams owned by the current user."""
    try:
        ids = (await _json_body(request)).get("diagram_ids", [])
        for diagram_id in ids:
            diagram = db.get(Diagram, diagram_id)
            if (
                diagram
                and diagram.user_id == current_user.id
                and diagram.note_id is None
            ):
                db.delete(diagram)
        db.commit()
        return JSONResponse({"status": "success", "message": "Draft diagrams cleaned up."})
    except Exception as e:
        db.rollback()
        logger.exception("[cleanup_draft_diagrams] Error: %s", e)
        return JSONResponse(
            {
                "status": "error",
                "message": "Something went wrong while processing your request. Please try again.",
            },
            status_code=500,
        )
