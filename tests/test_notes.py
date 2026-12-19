import base64
import json

from sqlalchemy import select

from app.models import Diagram, Note


# ── Auth guard ────────────────────────────────────────────────────────────────


def test_notes_requires_login(client):
    response = client.get("/notes")
    assert response.status_code == 302
    assert "/login" in response.headers["location"]


def test_notes_page_loads_for_logged_in_users(logged_in_client):
    response = logged_in_client.get("/notes")
    assert response.status_code == 200
    assert b"My Notes" in response.content


# ── Ownership ─────────────────────────────────────────────────────────────────


def _create_other_user_and_note(db, other_user, in_bin=False):
    """Helper: create a note owned by other_user."""
    other_note = Note(
        title="Secret note",
        md_content="secret",
        html_content="<p>secret</p>",
        in_bin=in_bin,
        user_id=other_user.id,
        meta_data={},
    )
    db.add(other_note)
    db.commit()
    db.refresh(other_note)
    return other_note


def test_notes_page_shows_own_and_hides_other_users_notes(
    logged_in_client, db, user, other_user
):
    _create_other_user_and_note(db, other_user, in_bin=False)
    my_note = Note(
        title="My visible note",
        md_content="# Mine",
        html_content="<p>Mine</p>",
        in_bin=False,
        user_id=user.id,
        meta_data={},
    )
    db.add(my_note)
    db.commit()

    response = logged_in_client.get("/notes")
    assert response.status_code == 200
    assert b"My visible note" in response.content
    assert b"Secret note" not in response.content


def test_user_cannot_edit_other_users_note(logged_in_client, db, other_user):
    other_note = _create_other_user_and_note(db, other_user, in_bin=False)
    note_id = other_note.id

    response = logged_in_client.get(f"/edit/{note_id}")
    assert response.status_code == 303
    assert "/notes" in response.headers["location"]

    db.refresh(other_note)
    assert other_note.md_content == "secret"
    assert other_note.html_content == "<p>secret</p>"
    assert other_note.in_bin is False


def test_user_cannot_move_other_users_note_to_bin(logged_in_client, db, other_user):
    other_note = _create_other_user_and_note(db, other_user, in_bin=False)
    note_id = other_note.id

    response = logged_in_client.post(f"/move_to_bin/{note_id}")
    data = response.json()
    assert data[1] == "error"

    db.refresh(other_note)
    assert other_note.in_bin is False


def test_user_cannot_delete_other_users_note(logged_in_client, db, other_user):
    other_note = _create_other_user_and_note(db, other_user, in_bin=False)
    note_id = other_note.id

    response = logged_in_client.post(f"/delete/{note_id}")
    data = response.json()
    assert data[1] == "error"

    still_there = db.get(Note, note_id)
    assert still_there is not None


def test_user_cannot_restore_other_users_note(logged_in_client, db, other_user):
    other_note = _create_other_user_and_note(db, other_user, in_bin=True)
    note_id = other_note.id

    response = logged_in_client.post(f"/restore/{note_id}")
    data = response.json()
    assert data[1] == "error"

    db.refresh(other_note)
    assert other_note.in_bin is True


def test_notes_page_only_shows_current_users_notes(logged_in_client, db, other_user):
    _create_other_user_and_note(db, other_user, in_bin=False)

    response = logged_in_client.get("/notes")
    assert response.status_code == 200
    assert b"Secret note" not in response.content


def test_add_note_creates_note_and_runs_background_tasks(
    logged_in_client, db, user, monkeypatch
):
    bg_calls = []
    monkeypatch.setattr(
        "app.notes.routes.upsert_note_vector",
        lambda note: bg_calls.append(note.id),
    )

    title = "My first note"
    md_content = "# Hello World\nMy note is **cool**"
    html_content = "<h1>Hello World</h1>\n<p>My note is <strong>cool</strong></p>"

    response = logged_in_client.post(
        "/add_note",
        data={
            "title": title,
            "content": md_content,
            "html_content": html_content,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"My Notes" in response.content
    assert b"My first note" in response.content

    note = db.execute(
        select(Note)
        .where(Note.title == title)
        .where(Note.user_id == user.id)
    ).scalar_one()

    assert note.md_content == md_content
    assert note.html_content == html_content
    assert note.in_bin is False
    assert bg_calls == [note.id]


def test_edit_note_updates_content(logged_in_client, db, user, monkeypatch):
    monkeypatch.setattr("app.notes.routes.upsert_note_vector", lambda note: None)
    original_md = "# Hello World"
    original_html = "<h1>Hello World</h1>"

    note = Note(
        title="Note",
        md_content=original_md,
        html_content=original_html,
        in_bin=False,
        user_id=user.id,
        meta_data={},
    )
    db.add(note)
    db.commit()
    db.refresh(note)

    new_md = "# Edited Note\nUnique test marker 7f3a"
    new_html = "<h1>Edited Note</h1><p>Unique test marker 7f3a</p>"

    response = logged_in_client.post(
        f"/edit/{note.id}",
        data={
            "content": new_md,
            "html_content": new_html,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Unique test marker 7f3a" in response.content

    db.refresh(note)
    assert note.md_content == new_md
    assert note.html_content == new_html


def test_diagram_xmlpng_save_image_data_and_restore(logged_in_client, db, user):
    png_bytes = b"\x89PNG\r\n\x1a\nfake-xmlpng-bytes"
    xmlpng_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    save_resp = logged_in_client.post("/save_diagram", json={"img_data": xmlpng_url})
    assert save_resp.status_code == 200
    saved = save_resp.json()
    assert saved["status"] == "success"
    d_id = saved["id"]

    img_resp = logged_in_client.get(f"/diagram_image/{d_id}.png")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/png")
    assert img_resp.content == png_bytes

    data_resp = logged_in_client.get(f"/diagram_data/{d_id}")
    assert data_resp.status_code == 200
    assert data_resp.json()["diagram_data"] == xmlpng_url

    note = Note(
        title="Draw.io Note",
        md_content=f"![Diagram](/diagram_image/{d_id}.png)",
        html_content=f'<img src="/diagram_image/{d_id}.png">',
        in_bin=False,
        user_id=user.id,
        meta_data={},
    )
    db.add(note)
    db.flush()
    diagram = db.get(Diagram, d_id)
    diagram.note_id = note.id
    db.commit()

    updated_url = "data:image/png;base64," + base64.b64encode(b"updated-xmlpng").decode("ascii")
    edit_resp = logged_in_client.post(
        "/save_diagram", json={"id": d_id, "img_data": updated_url}
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["dirty"] is True

    restore_resp = logged_in_client.post("/restore_diagrams", json={"diagram_ids": [d_id]})
    assert restore_resp.status_code == 200
    db.refresh(diagram)
    assert diagram.diagram_data == xmlpng_url
    assert diagram.original_diagram_data is None


def test_fetch_flash_header_emitted_on_json_requests(app, client, monkeypatch):
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from app.core.flash import flash

    @app.get("/__test_flash_route")
    def _test_flash_route(request: Request):
        flash(request, "Saved cleanly", "success")
        return JSONResponse({"ok": True})

    res = client.get("/__test_flash_route", headers={"X-Requested-With": "fetch"})
    assert res.status_code == 200
    raw = res.headers.get("X-Flash-Messages")
    assert raw is not None
    assert json.loads(raw) == [["success", "Saved cleanly"]]
