from utils import *

def test_create_code_is_six_digit_string():
    code = create_code()
    assert isinstance(code,str)
    assert len(code)==6
    assert code.isdigit()

def test_create_code_is_random():
    codes = {create_code() for _ in range(50)}
    assert len(codes) > 1

def test_get_welcome_message_contains_username():
    for _ in range(50):
        msg = get_welcome_message("John")
        assert "John" in msg

def test_md_to_html_converts_heading():
    result = md_to_html("# Hello World!")
    assert "<h1>Hello World!</h1>" in result


def test_md_to_html_converts_bold():
    result = md_to_html("This is **bold** text.")
    assert "<strong>bold</strong>" in result


def test_md_to_html_converts_fenced_code():
    md = "```python\nprint('hi')\n```"
    result = md_to_html(md)
    assert "print" in result
    assert "<code" in result or "<pre" in result


def test_md_to_html_wraps_plain_text_in_paragraph():
    result = md_to_html("Hello World")
    assert "<p>Hello World</p>" in result


def test_md_to_html_preserves_inline_and_display_latex():
    md = r"Inline $x_1 + x_2$ and \(a_1\) and $$\frac{a}{b}$$ and \[E = mc^2\]"
    result = md_to_html(md)
    assert "$x_1 + x_2$" in result
    assert r"\(a_1\)" in result
    assert r"$$\frac{a}{b}$$" in result
    assert r"\[E = mc^2\]" in result
    assert "<em>" not in result
    assert "arithmatex" not in result


def test_templates_contain_no_external_cdn_assets():
    import pathlib
    import re

    templates_dir = pathlib.Path(__file__).resolve().parent.parent / "templates"
    script_re = re.compile(r'<script\b[^>]*\bsrc=["\'](https?://[^"\']+)["\']', re.IGNORECASE)
    link_re = re.compile(
        r'<link\b[^>]*\brel=["\']stylesheet["\'][^>]*\bhref=["\'](https?://[^"\']+)["\']',
        re.IGNORECASE,
    )

    offenders = []
    for html_file in sorted(templates_dir.rglob("*.html")):
        content = html_file.read_text(encoding="utf-8")
        for pattern in (script_re, link_re):
            for match in pattern.finditer(content):
                offenders.append(f"{html_file.name}: {match.group(1)}")

    assert offenders == [], f"External CDN URLs found in templates: {offenders}"


def test_drawio_kennedy_mode_and_eraser_plugin_setup(logged_in_client):
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    base_html = (root / "templates" / "base.html").read_text(encoding="utf-8")
    assert "ui=kennedy&libraries=1" in base_html
    assert "ui=min" not in base_html
    assert "ui=sketch" not in base_html
    assert "format=0" not in base_html
    assert "NVLEARN_DRAWIO_BASE_URL" in base_html

    plugin_js = (root / "static" / "js" / "nvlearn-eraser.js").read_text(encoding="utf-8")
    assert "toggleEraser" in plugin_js
    assert "Eraser (E)" in plugin_js
    assert "isDarkTheme" in plugin_js
    assert "syncTheme" in plugin_js
    assert "MutationObserver" in plugin_js
    assert "geActive" in plugin_js
    assert "insertFreehand" in plugin_js

    installer_py = (root / "scripts" / "install_drawio.py").read_text(encoding="utf-8")
    assert "nvlearn-eraser.js" in installer_py
    assert "PostConfig.js" in installer_py
    assert "install_nvlearn_plugin" in installer_py

    resp = logged_in_client.get("/notes")
    assert resp.status_code == 200
    assert b"window.NVLEARN_DRAWIO_BASE_URL" in resp.content
    assert b"window.NVLEARN_DRAWIO_IS_LOCAL" in resp.content
