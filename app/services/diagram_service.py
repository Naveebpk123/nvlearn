"""Helpers to associate, strip, and rehydrate Diagram records for notes."""

import json
import logging
import re
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.database import get_active_db
from ..models import Diagram

logger = logging.getLogger(__name__)


def associate_diagrams_with_note(
    note, draft_diagram_ids=None, db: Optional[Session] = None
):
    """Link referenced and draft Diagram rows to a saved note, and clean up unreferenced ones."""
    session = db or get_active_db()
    if session is None:
        raise RuntimeError("associate_diagrams_with_note requires an active DB session")

    combined_content = f"{note.md_content or ''} {note.html_content or ''}"

    patterns = [
        r'data-diagram-id=["\'](\d+)["\']',
        r'/diagram_image/(\d+)\.png',
    ]
    current_diagram_ids = set()
    if combined_content.strip():
        for pattern in patterns:
            matches = re.findall(pattern, combined_content)
            current_diagram_ids.update(int(d_id) for d_id in matches)

    if draft_diagram_ids:
        try:
            if isinstance(draft_diagram_ids, str):
                draft_ids = json.loads(draft_diagram_ids)
            else:
                draft_ids = draft_diagram_ids
            for d_id in draft_ids:
                d_id_int = int(d_id)
                if d_id_int not in current_diagram_ids:
                    diagram = session.get(Diagram, d_id_int)
                    if (
                        diagram
                        and diagram.user_id == note.user_id
                        and diagram.note_id is None
                    ):
                        session.delete(diagram)
        except Exception as e:
            logger.warning(
                "[associate_diagrams_with_note] Error processing draft_diagram_ids: %s", e
            )

    existing_diagrams = session.scalars(
        select(Diagram).where(Diagram.note_id == note.id)
    ).all()

    for diagram in existing_diagrams:
        if diagram.id not in current_diagram_ids:
            session.delete(diagram)

    for d_id in current_diagram_ids:
        diagram = session.get(Diagram, d_id)
        if diagram and diagram.user_id == note.user_id:
            diagram.note_id = note.id
            diagram.original_diagram_data = None
            diagram.dirty_since = None

    session.commit()


def prepare_note_and_diagrams(md_content, user_id, db: Optional[Session] = None):
    """Strip diagram image links into text placeholders and return (cleaned_md, diagram_images)."""
    if not md_content:
        return md_content, []

    session = db or get_active_db()
    patterns = [
        r'/diagram_image/(\d+)\.png',
        r'data-diagram-id=["\'](\d+)["\']',
    ]
    diagram_ids = set()
    for pattern in patterns:
        matches = re.findall(pattern, md_content)
        diagram_ids.update(int(d_id) for d_id in matches)

    image_parts = []
    if session is not None:
        for d_id in diagram_ids:
            diagram = session.get(Diagram, d_id)
            if diagram and diagram.user_id == user_id and diagram.diagram_data:
                raw_data = diagram.diagram_data
                if "," in raw_data:
                    base64_str = raw_data.split(",", 1)[1]
                else:
                    base64_str = raw_data
                base64_str = base64_str.replace(" ", "+").strip()
                image_parts.append(
                    {
                        "inline_data": {
                            "mime_type": "image/png",
                            "data": base64_str,
                        }
                    }
                )

    cleaned_md = re.sub(
        r'<img[^>]*\/diagram_image\/(\d+)\.png[^>]*>',
        r'\n[Diagram ID: \1]\n',
        md_content,
    )
    return cleaned_md, image_parts
