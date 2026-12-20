# NVLearn

NVLearn is a FastAPI-based study companion that helps students turn their notes into active learning material. It combines note taking, AI-assisted organization, flashcards, quizzes, search, and email verification in one personal study workspace.

## What This Project Solves

Students often collect notes but do not always have an easy way to revise them actively. NVLearn solves that by turning a simple note library into a study system:

- Store personal notes in one account-based workspace.
- Automatically generate metadata such as tags and summaries for notes.
- Search through notes from the navigation search using keyword matching combined with vector similarity.
- Use AI note actions with vector similarity search across note titles, tags, summaries, and note content.
- Filter notes by tags extracted as part of note metadata generation.
- Sort the notes list by title or recent activity.
- Ask an AI assistant to create notes, retrieve relevant notes, modify notes, generate flashcards, and generate quizzes.
- Save useful flashcard sets and quiz results for later practice.
- Keep unfinished AI-generated flashcards and quizzes temporary so the database does not fill up with unused practice material.

In short: NVLearn helps a learner move from passive note storage to active revision.

## Main Features

- **Self-Configuring Two-Mode Authentication & Setup**:
  - First-run `/setup` wizard and request middleware guard that directs unconfigured instances to initial setup.
  - **Single-User Local Mode**: zero-password automatic sign-in (`local@nvlearn.local`) for private desktop/local use with no login prompt.
  - **Multi-User Mode**: account registration and login with password hashing, toggleable 6-digit Gmail OTP verification (`require_email_confirmation`), password visibility toggles, `/logout` session sign-out, and admin **Instance & Account Mode** controls in Settings.
- **Sliding Window Counter Rate Limiting**:
  - In-memory, thread-safe limiter (`app/core/rate_limit.py`) using `time.monotonic()` that returns HTTP `429` + `Retry-After` across auth, OTP verification, SMTP test, AI chat, upload, and settings-test endpoints.
  - Includes a 5-guess OTP hard cap that invalidates pending 2FA codes after repeated wrong guesses, plus `/ai-chat` cooldown locking (`rateLimitUntil`) and single failure-bubble deduplication (`#activeAiFailureBubble`) so blocked attempts don't pile up in the UI or pollute `ChatMessage` history.
- **Strict BYOK & Role-Based AI Configuration**:
  - Zero server-side default AI keys; users configure personal credentials in **Settings → AI & API Key** (`/settings#ai`), encrypted at rest with Fernet (`SECRET_KEY`).
  - Independent provider and model selection (**Google Gemini**, **Cloudflare Workers AI**, and **OpenAI-compatible** endpoints such as local Ollama `http://localhost:11434/v1`, OpenRouter, Groq, or LM Studio, with no cross-provider fallback) across two roles:
    - **Note & Study Engine**: powers note creation/editing, NVLearn AI chat responses, flashcards, quizzes, post-upload note formatting (`format_note_content`), OCR diagram region localization (`detect_regions`, which requires **Google Gemini** when processing scanned PDFs/camera photos, with `pytesseract` fallback), and background note metadata/title generation.
    - **Intent Router**: powers user intent classification, search topic extraction, and multi-action routing (`ask_intent_router`).
  - Explicit per-role model selection (`Fetch Models` via `/v1/models` or `client.models.list()`), optional Gemini `"auto"` quota-rolling mode (6-hour per-key cache and thread-safe per-key rate-limit blacklisting: `PerDay` / `limit: 0` until midnight PT, `PerMinute` for 65s), plus per-user **AI Response Timeout** (`15–600s`, default `180s`) and **Context Window** (`2,048–131,072` tokens, default `6,000`).
- Personal note CRUD workflow:
  - create notes
  - edit notes
  - move notes to bin
  - restore notes
  - permanently delete notes
- **TipTap v3 Note Editor & Live Equations**:
  - Local, offline-ready rich-text Markdown editor (`static/js/tiptap-bundle.js`) with a wider 1040px editing layout and fullscreen mode.
  - Structured tables with contextual row/column controls, syntax-highlighted code blocks (`lowlight`), and a customizable toolbar.
  - Live inline (`$...$`) and display (`$$...$$`) **KaTeX** equation rendering directly inside the editor, plus a centered **Equation Editor** modal with real-time preview and symbol shortcuts (replacing the old Read Mode toggle).
- Integrated Draw.io visual diagramming (`ui=kennedy` classic website UI with theme sync):
  - Uses Draw.io's full default classic website layout (`ui=kennedy&libraries=1` with File/Edit/View/Arrange/Extras/Help menubar, Shapes sidebar, and Diagram/Style Format panel) synced automatically with NVLearn's light/dark theme (`dark=0|1`), plus a native toolbar **Vector Eraser (`E`)** right beside **Freehand (`X`)** (`nvlearn-eraser.js` via `PostConfig.js`).
  - Create and insert freehand sketches, flowcharts, UML diagrams, mind maps, and technical drawings directly inside notes.
  - Click any existing diagram image in the note editor to re-open and continue drawing/editing.
  - Active pointer cursor and visual highlight indicators when hovering over diagram images.
  - Export diagrams in `xmlpng` format with embedded editable XML metadata for full editability.
  - Toggle Draw.io modal window between centered floating mode and 100vw/100vh full-screen view.
- **Section-Wise OCR & Inline Diagram Localization** (`app/services/extraction_service.py`):
  - Splits PDFs, DOCX files, and camera photos into ordered `Region(text | diagram)` blocks in human reading order so diagrams sit **inline** where they appeared on the page rather than being appended at the end.
  - **Digital PDFs**: Deterministic `pymupdf` (`get_text("dict")`) extraction of text blocks, raster images, and clustered vector drawings (`>60×60 pt`), sorted using spanning-band and vertical column-gutter detection so multi-column papers and full-width figures never interleave.
  - **DOCX Files**: Sequential `word/document.xml` traversal preserving inline images (`a:blip` / `v:imagedata`, skipping duplicate `<mc:Fallback>` blocks) and converting Word tables (`w:tbl`) into Markdown pipe tables.
  - **Camera Multi-Photo & Scanned Pages**: EXIF-transposed photos and 200 DPI scanned PDF pages are packed via **dynamic byte-budget batching** (up to **19 MB base64 per vision request**, 1 MB under the 20 MB ceiling; up to **45 MB** client camera cap / **50 MB** server upload limit—removing the old 8-photo count cap). Multimodal OCR (`detect_regions`, `max_output_tokens=32768`) runs via the **Note & Study Engine** when **Google Gemini** is selected to detect `box_2d` coordinates (`0–1000`) and transcribe handwritten/printed text & LaTeX in one pass; `Pillow` crops each diagram with 15px padding inline, with recursive half-batch splitting and `pytesseract` fallback when unavailable or on error.
- **AI Post-Formatting Polish**:
  - `format_note_content` runs a text-only **Note & Study Engine** pass (using whichever provider—Gemini, Cloudflare, or OpenAI-compatible/Ollama—is configured for that role) that cleans up paragraph walls, headings, lists, and tables while keeping `%%__DIAGRAM_N__%%` placeholders anchored in place (guarded by placeholder-preservation, invented-ID rejection, and a 5% word-drift tolerance). Any failure falls back to the extracted text, so uploads always succeed.
- AI-generated Mermaid diagrams for notes:
  - When creating a note, the AI can generate a Mermaid flowchart, sequence diagram, or other helpful visual when it improves the explanation.
  - When editing a note, users can ask the AI to add a new Mermaid diagram without changing existing diagram images or unrelated note content.
  - Mermaid source is converted in the background into a saved, editable Draw.io diagram and inserted into the note (and synced into an open editor), so it can later be opened and refined in the diagram editor.
- Diagram-aware AI note actions:
  - The AI receives diagram images together with the note text when it creates metadata, answers questions, summarizes, searches, or performs other note actions.
  - This lets the AI use diagrams already embedded in a note as part of its understanding, rather than treating them as ignored attachments.
- **Persistent AI Chat Sessions**:
  - Server-backed chat history (`ChatSession` / `ChatMessage`) with automatic AI-generated session titles (`rename_chat`), sidebar **Chats** modal, inline rename, and delete.
  - Backend loads up to the last 50 messages and trims conversation history to fit inside the user's configured **Context Window** (`ai_context_window`, defaulting to `MAX_CONTEXT_TOKENS = 6,000` in `app/config.py`) while reserving headroom for system instructions and completion tokens.
- **Universal Markdown & LaTeX Rendering**:
  - Math-protected Markdown rendering (`Marked.js` + `DOMPurify` on the client, `md_to_html` on the server) and Light/Dark typography styling (headings, tables, blockquotes, fenced code blocks) across AI chat, saved sessions, and flashcards.
- AI note generation, search, edit-note actions, and ChromaDB-backed vector search (with improved search topic extraction).
- AI flashcard and quiz generation, Practice Hub, flashcard review analytics, and quiz scoring/tag analytics (with aligned quiz card stats).
- Client-side note sorting by title and last-opened time.
- Background cleanup jobs for unsaved flashcards, quizzes, and draft diagrams.
- **Configurable Study Break Reminders**:
  - Non-destructive full-screen break overlay (`Settings → Breaks`, default every `25` minutes of active study for a `1`-minute rest) that preserves unsaved notes, Draw.io canvases, and quizzes underneath.
  - Cycles through short stretch/eye-rest prompts, excludes break time from the next study interval, tracks active study time across navigation and multiple tabs (`localStorage` + `visibilitychange`), provides a **Skip Break** button and footer link to `/settings/#breaks`, and plays a soft offline Web Audio API chime.
- SQLite database storage (WAL mode with 30s `busy_timeout`) through SQLAlchemy and local ChromaDB vector storage.

## Tech Stack

- Python
- **FastAPI** & **Uvicorn** (`create_app()` ASGI factory + modular `APIRouter`s + `BackgroundTasks`)
- **Starlette** (`SessionMiddleware` cookie sessions, `StaticFiles`, exception handlers) & **Jinja2** (`Jinja2Templates`)
- **SQLAlchemy** & **Alembic**
- **HTTPX** (test client / async transport) & `itsdangerous` / `python-multipart`
- SQLite (WAL mode + 30s `busy_timeout`)
- APScheduler
- python-dotenv
- `cryptography` (Fernet encryption for saved API keys and SMTP credentials)
- **TipTap v3** (`static/js/tiptap-bundle.js` with `@tiptap/markdown`, `@tiptap/extension-table`, `@tiptap/extension-code-block-lowlight`, `@tiptap/extension-mathematics`, and local **KaTeX** assets)
- **Marked.js** & **DOMPurify** (vendored locally under `static/vendor/` for offline math-protected Markdown rendering in chat)
- **MathJax v3** (vendored locally under `static/vendor/mathjax/` with `.woff` fonts for offline LaTeX rendering in chat and flashcards)
- **ApexCharts** (vendored locally under `static/vendor/apexcharts/` for offline Practice Hub analytics)
- **Draw.io** (`ui=kennedy` classic website UI with automatic light/dark theme sync and integrated toolbar **Vector Eraser (`E`)** next to **Freehand (`X`)** via `nvlearn-eraser.js`; supports self-hosted offline static bundle under `static/vendor/drawio/` via `scripts/install_drawio.py`, with automatic fallback to `embed.diagrams.net`) & Mermaid diagram syntax
- **Role-Based BYOK AI (`ai_service.py`)** supporting **Note & Study Engine** and **Intent Router** across three providers:
  - **Google Gemini API**: dynamic `client.models.list()` discovery, optional `"auto"` quota-rolling mode with per-key rate-limit cooldowns, explicit model selection, and multimodal vision OCR (`detect_regions`).
  - **Cloudflare Workers AI**: REST API integration (`/accounts/<id>/ai/run/<model>`) with structured JSON schema output for **Intent Router** and selectable `@cf/...` or custom model IDs.
  - **OpenAI-Compatible Endpoints** (`/v1/chat/completions` & `/v1/models`): local or hosted endpoints including **Ollama** (`http://localhost:11434/v1`), **LM Studio**, **OpenRouter**, **Groq**, and **vLLM** with optional API keys and automatic `response_format` schema fallback.
- ChromaDB
- GitHub Actions CI (`pytest`)
- Gmail SMTP or another compatible SMTP email account
- HTML, CSS, and vanilla JavaScript

## Architecture at a Glance

NVLearn uses a **FastAPI application factory** and modular **`APIRouter`** architecture. Each user-facing feature lives under `app/<feature>/`, shared FastAPI infrastructure (`database.py`, `auth.py`, `flash.py`, `templates.py`, `csrf.py`, `rate_limit.py`, `ai_cancel.py`, `security.py`, `context.py`) lives under `app/core/`, and shared business logic lives in `app/services/`. Blocking AI/OCR calls run off the event loop via `asyncio.to_thread(...)`, and note metadata + vector indexing run immediately after saving via FastAPI `BackgroundTasks`.

```text
run.py                          ← start here (uvicorn factory)
    │
    ▼
app/__init__.py  (create_app)
    ├── loads Config (app/config.py) & SQLite WAL + 30s busy_timeout (app/core/database.py)
    ├── attaches Starlette SessionMiddleware, flash header middleware, & /setup/auth guard
    ├── mounts /static & registers feature APIRouters
    │     ├── main/      auth/      notes/      uploads/
    │     └── diagrams/  ai/        chat/       practice/   settings/
    └── manages APScheduler via FastAPI lifespan (app/jobs.py)
                │
                ▼
        app/services/*          ← shared business logic + BackgroundTasks workers
                │
                ▼
        ai_service.py, utils.py, vector_store.py, prompts.py
        (external integrations + utilities)
```

**Why this pattern?**

- **Testability** — `create_app(TestConfig)` returns an isolated FastAPI app backed by an in-memory `StaticPool` SQLite DB and `get_db` dependency override per test run.
- **Isolation** — each feature owns its own `APIRouter` and imports only the services and dependencies it needs.
- **Responsive UI** — note creation, editing, and uploads commit immediately to SQLite while FastAPI `BackgroundTasks` handles metadata generation and ChromaDB indexing asynchronously.
- **No URL changes** — routers are included without legacy URL rewrites, so every existing HTTP route, bookmark, and JavaScript `fetch()` call works identically.

## Project Structure

```text
study-project/
+-- run.py                 # Application entrypoint — launches Uvicorn on app:create_app
+-- app/
|   +-- __init__.py        # create_app() ASGI factory, SessionMiddleware, flash/auth middleware, lifespan scheduler, error handlers
|   +-- config.py          # Config class (SECRET_KEY, DB URI, TTLs, MAX_CONTEXT_TOKENS, AI_REQUEST_TIMEOUT, DEFAULT_TAGS)
|   +-- extensions.py      # APScheduler instance + declarative Base re-export
|   +-- models.py          # Note, User (with role-based encrypted AI & break settings), SystemConfig, Flashcard, Quiz, QuizAttempt, Diagram, ChatSession, ChatMessage
|   +-- jobs.py            # Background scheduler jobs + FastAPI BackgroundTasks worker (run_post_save_note_tasks)
|   +-- core/              # FastAPI infrastructure
|   |   +-- ai_cancel.py   # User-scoped in-memory cancellation registry for in-flight AI requests
|   |   +-- auth.py        # get_current_user, require_user (302/401), require_admin, session login/logout
|   |   +-- context.py     # contextvars for active DB session, user, and app config
|   |   +-- csrf.py        # SessionMiddleware-backed CSRF token helpers
|   |   +-- database.py    # Engine, SQLite WAL pragmas, SessionLocal, Base, get_db()
|   |   +-- flash.py       # Session flash queue + X-Flash-Messages header helpers
|   |   +-- rate_limit.py  # In-memory Sliding Window Counter rate limiter & 429 helpers
|   |   +-- security.py    # Werkzeug-compatible pbkdf2/scrypt password hashing & verification
|   |   +-- templates.py   # Jinja2Templates bridge with Flask-compatible url_for & globals
|   +-- services/
|   |   +-- auth_service.py        # 2FA session helpers
|   |   +-- diagram_service.py     # diagram linking + multimodal preparation
|   |   +-- extraction_service.py  # section-wise PDF/DOCX/image OCR + diagram localization
|   |   +-- metadata_service.py    # AI metadata generation + normalization
|   |   +-- note_service.py        # vector search, chunking, token trimming, batch summaries
|   +-- main/              # Home, About
|   +-- auth/              # First-run /setup, SMTP test, register, login, logout
|   +-- notes/             # CRUD, bin, search, Mermaid conversion, BackgroundTasks indexing
|   +-- uploads/           # Async PDF/DOCX/multi-photo camera ingestion (asyncio.to_thread + BackgroundTasks)
|   +-- diagrams/          # save, restore, image serving
|   +-- ai/                # chat + async multi-action AI orchestrator + missing-key warning state
|   +-- chat/              # persistent chat session list, get, rename, delete
|   +-- practice/          # flashcards, quizzes, analytics
|   +-- settings/          # Profile, instance auth controls, Break Reminders, role-based BYOK AI settings, Fernet crypto helpers
|       +-- crypto.py      # SHA-256 + Fernet encrypt_secret / decrypt_secret
|       +-- routes.py      # Settings UI + profile, role AI key, break prefs, and instance auth endpoints
+-- ai_service.py          # Strict BYOK role-based routing (Gemini, Cloudflare Workers AI, OpenAI-compatible) + model discovery & timeout handling
+-- utils.py               # Pure helpers (math-protected md_to_html, 2FA codes, greetings)
+-- prompts.py             # AI system prompts for chat, notes, flashcards, quizzes, metadata
+-- vector_store.py        # ChromaDB vector store helpers for note embeddings and semantic search
+-- sync.py                # Rebuilds ChromaDB vectors from the SQLite notes database
+-- alembic.ini            # Root Alembic configuration pointing to migrations/
+-- migrations/            # Alembic migration environment and version history
+-- .env.example           # Example environment variables
+-- .env                   # Local secrets file, should not be committed
+-- instance/
|   +-- notes.db           # SQLite database, created/used locally
|   +-- chroma_db/         # ChromaDB vector database, created/used locally
+-- scripts/
|   +-- install_drawio.py  # Zero-dependency installer for offline Draw.io static bundle
+-- static/
|   +-- css/styles.css     # App styles (light/dark themes, break overlay, markdown typography, TipTap)
|   +-- js/script.js       # Client-side interactions, fetch flash interceptor, break timer, Markdown/MathJax renderer
|   +-- js/nvlearn-eraser.js # Native Draw.io toolbar Vector Eraser (E) plugin next to Freehand (X)
|   +-- js/tiptap-bundle.js # Local offline-ready TipTap v3 + KaTeX + lowlight bundle
|   +-- vendor/            # Vendored offline JS/font assets (marked, dompurify, mathjax, apexcharts, katex, optional drawio/)
+-- templates/             # Jinja2 templates
+-- tests/                 # Pytest suite (FastAPI TestClient across 10 modules)
```

## Requirements

Install Python 3.10 or newer. Python 3.11+ is recommended.

Only Python and a `SECRET_KEY` in `.env` are required to boot NVLearn. Personal AI credentials (**Google Gemini**, **Cloudflare Workers AI**, and/or **OpenAI-compatible** endpoints such as local Ollama) and optional Gmail SMTP credentials are configured directly in the browser via `/setup` and **Settings** (`/settings#ai`).

The native **Tesseract OCR engine** is optional and is only needed for the local `pytesseract` OCR fallback when Google Gemini vision OCR is unavailable or errors.

## Installation Guide

### 1. Open the Project Folder

On Windows PowerShell:

```powershell
cd C:\Users\Naveeb\Desktop\study-project
```

### 2. Create a Virtual Environment

```powershell
python -m venv .venv
```

### 3. Activate the Virtual Environment

```powershell
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation scripts, run this once in the same terminal:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Then activate again:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 4. Install Dependencies

Install the project dependencies from `requirements.txt`:

```powershell
pip install -r requirements.txt
```
```powershell
pip install -r requirements-dev.txt  # for running tests
```

Optional but recommended:

```powershell
python -m pip install --upgrade pip
```

### 5. Create the Environment File

Copy `.env.example` to `.env`:

```powershell
copy .env.example .env
```

Generate a persistent `SECRET_KEY` and set it in `.env`:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Add `SECRET_KEY=<generated_hex>` to `.env` (this signs Starlette `SessionMiddleware` cookies and derives the Fernet encryption key for saved API keys and SMTP passwords).

### 6. Initialize the SQLite Database

With `.env` in place, build `instance/notes.db` using Alembic:

```powershell
alembic upgrade head
```

### 7. Install Offline Draw.io Support (Optional / Recommended)

To use the Draw.io diagram editor and Mermaid-to-Draw.io background converter completely offline, run the zero-dependency installer once while online:

```powershell
python scripts/install_drawio.py
```

This extracts the static Draw.io webapp into `static/vendor/drawio/` (gitignored), copies `static/js/nvlearn-eraser.js` into `static/vendor/drawio/plugins/`, and registers it in `js/PostConfig.js` so the native toolbar Vector Eraser (`E`) next to Freehand (`X`) loads even in `offline=1` mode. If `static/vendor/drawio/index.html` is not present, NVLearn automatically falls back to `https://embed.diagrams.net/`.

### 8. Install Tesseract OCR Engine (Optional Fallback)

`pytesseract` in `requirements.txt` is only a Python wrapper — it does **not** install the native Tesseract binary itself. You only need the system engine if you want the local `pytesseract` OCR fallback when Google Gemini vision OCR is unavailable or errors.

| OS | Install Command / Source |
| :--- | :--- |
| **Windows** | `winget install --id UB-Mannheim.TesseractOCR --exact --source winget` (or download the 64-bit installer from `https://github.com/UB-Mannheim/tesseract/wiki`). Add the install folder (typically `C:\Program Files\Tesseract-OCR`) to your system `PATH` if the installer does not add it, then open a new terminal. |
| **macOS (Homebrew)** | `brew install tesseract` (optional: `brew install tesseract-lang` for additional languages) |
| **Ubuntu / Debian** | `sudo apt install tesseract-ocr` (optional: `sudo apt install tesseract-ocr-<lang>` for additional languages) |

Verify the installation in a **new** terminal window:

```powershell
tesseract --version
```

If `tesseract --version` works in a terminal but Python still raises `TesseractNotFoundError`, set `pytesseract.pytesseract.tesseract_cmd` to the full executable path (for example, `r"C:\Program Files\Tesseract-OCR\tesseract.exe"` on Windows).

### 9. Install with a Provided Database

If you received a pre-made `notes.db` file, use it to start with its existing accounts, notes, diagrams, flashcards, and quizzes. Database files are intentionally excluded from Git, so obtain the file through the project owner or another approved private channel; it is not part of a normal clone.

Before copying it, stop NVLearn if it is running and preserve any database you already have. From the project folder in PowerShell:

```powershell
New-Item -ItemType Directory -Force instance
Copy-Item "C:\path\to\provided\notes.db" ".\instance\notes.db"
```

Do not overwrite an existing `instance/notes.db` unless you intend to replace all local application data. Make a backup first:

```powershell
Copy-Item ".\instance\notes.db" ".\instance\notes.backup.db"
```

The SQLite database does not include the local ChromaDB vector index. After copying the database and setting `SECRET_KEY` in `.env` (matching the key used to encrypt any stored credentials in that database), rebuild the vector index:

```powershell
python sync.py
```

The script indexes every active (non-binned) note and reports the sync result. It may take time for large note libraries, so run it only when the index is missing or stale — for example after copying `notes.db` or deleting `instance/chroma_db/`. If notes fail to sync, check the terminal logs and run the command again after resolving the reported issue.

## Environment Variables and API Keys

NVLearn runs strictly in **Bring-Your-Own-Key (BYOK)** mode — there are no server-side default AI API keys. The app loads `.env` in `app/config.py` using `python-dotenv`.

### Environment Variables (`.env`)

- **`SECRET_KEY` (Required)**: Signs Starlette `SessionMiddleware` cookies (`nvlearn_session`) and derives the SHA-256 Fernet encryption key used by `app/settings/crypto.py` to encrypt saved AI API keys and SMTP passwords in `instance/notes.db`.

  > **Warning:** Do not rotate or delete `SECRET_KEY` after saving API keys or SMTP credentials in the database, or existing encrypted values will no longer decrypt and will need to be re-entered in Settings.

- **`EMAIL` and `APP_PASSWORD` (Optional Fallbacks)**: Only used if Gmail SMTP credentials are not configured through the browser via `/setup` or **Settings → Profile → Instance & Account Mode**. If using Gmail, generate a 16-character Google App Password (with 2FA enabled) rather than your main Google password. `email_service.py` connects to `smtp.gmail.com` on port `587` (`STARTTLS`).
- **`AI_REQUEST_TIMEOUT` and `MAX_CONTEXT_TOKENS` (Optional Defaults)**: Global fallback defaults read by `app/config.py` (`180` seconds and `6,000` tokens respectively) before per-user overrides are configured in **Settings → AI & API Key**.

### Configuring AI API Keys in Settings (`/settings#ai`)

AI credentials, selected models, response timeouts, and context windows are configured per user in **Settings → AI & API Key** (`/settings#ai`) and stored encrypted in `notes.db`. When visiting `/ai-chat` with either role unconfigured, NVLearn displays a warning banner indicating which role still needs credentials.

Each user configures two independent AI roles (with **no cross-provider fallback** between them):

1. **Note & Study Engine** — Powers note creation/editing, NVLearn AI chat responses, flashcards, quizzes, post-upload note formatting (`format_note_content`), OCR diagram extraction (`detect_regions`, which requires Google Gemini), and background note title & tag generation (`app/jobs.py`).
2. **Intent Router** — Powers query intent classification, search topic extraction, and multi-action routing (`ask_intent_router`) in NVLearn AI.

Each role card has its own **Provider Dropdown** (**Google Gemini**, **Cloudflare Workers AI**, or **OpenAI-Compatible**), explicit **Model** selector (with **Fetch Models** and custom model ID input), masked credential inputs, **Test Connection**, and **Remove** actions.

Under **Study & Metadata Preferences**, you can also configure:
- **AI Response Timeout (seconds)**: `15–600s` (default `180s`). Enforced per individual AI action on backend provider calls, `/ai-response`, `/upload_note_file`, and Draw.io/Mermaid conversions. With NDJSON streaming (`Accept: application/x-ndjson`), the client timer resets at each `action_start` (with a 5s grace buffer), cancels in-flight work via `POST /ai/cancel` on abort, and rolls back any timed-out action so partial or late `Note`, `Flashcard`, `Quiz`, or `Diagram` rows are never saved.
- **Context Window (tokens)**: `2,048–131,072` tokens (default `6,000`, with quick-select chips for `4,096`, `8,192`, `16,384`, `32,768`, `65,536`).

#### Connecting Google Gemini

1. Open [Google AI Studio](https://aistudio.google.com/) and create an API key.
2. Paste it into the **Note & Study Engine** and/or **Intent Router** card with **Google Gemini** selected, choose **`Auto (Best Available / Quota-Aware)`** or a specific discovered model via **Fetch Models**, then click **Save** and **Test Connection**.
3. Note: Multimodal **OCR diagram extraction** (`detect_regions` for scanned PDFs and camera photos) requires **Google Gemini** selected in **Note & Study Engine**; otherwise uploads fall back to `pytesseract` / local text extraction.

**Dynamic Gemini Model Discovery & Rate-Limit Blacklisting:**

When `"auto"` is selected, `ai_service.py` calls `client.models.list()` per API key (cached for 6 hours per key fingerprint) and filters for text-capable `gemini-*` models supporting `generateContent`. Models are sorted dynamically by task tier and version (`prefer_lite=True` prioritizes Lite models for `Intent Router`, `metadata`, `batch_summary`, and `summarize`; `prefer_lite=False` prioritizes Flash/Pro models for heavy note, quiz, flashcard, and vision tasks). When a pinned model (`!= "auto"`) is chosen, NVLearn uses only that exact model. In `"auto"` mode, `429` rate limits apply a thread-safe per-key cooldown:
- `PerDay` / `limit: 0` quota errors blacklist that `(key, model)` pair until the next midnight Pacific Time (`00:00 PT`).
- `PerMinute` / transient `429` errors apply a `65`-second cooldown and immediately move to the next available model.

#### Connecting Cloudflare Workers AI

1. Sign in to the [Cloudflare dashboard](https://dash.cloudflare.com/), open **AI → Workers AI → Use REST API**, and copy your **Account ID**.
2. Select **Create a Workers AI API Token** (or create a custom token scoped to your account with **Workers AI - Read** and **Workers AI - Edit** permissions; [Cloudflare Workers AI REST API guide](https://developers.cloudflare.com/workers-ai/get-started/rest-api/)).
3. Select **Cloudflare Workers AI** in the **Intent Router** and/or **Note & Study Engine** card, pick a preset `@cf/...` model (or enter a custom model ID), paste your Account ID and API Token, and click **Save** + **Test Connection**.

#### Connecting OpenAI-Compatible Endpoints (Ollama, LM Studio, OpenRouter, Groq)

1. Select **OpenAI-Compatible** on the **Note & Study Engine** and/or **Intent Router** card.
2. Enter a Base URL or click a 1-click preset chip (**Ollama**: `http://localhost:11434/v1`, **LM Studio**: `http://localhost:1234/v1`, **OpenRouter**: `https://openrouter.ai/api/v1`, or **Groq**: `https://api.groq.com/openai/v1`).
3. Leave **API Key** blank for local servers (Ollama/LM Studio) or paste a provider key for hosted endpoints.
4. Click **Fetch Models** to query `/v1/models` and select your model (or enter a custom model ID), then click **Save** and **Test Connection**.
5. For local Ollama/reasoning models, increase **AI Response Timeout** (e.g. `180–300s`) and keep **Context Window** at or below your Ollama context length (`4,096` default on <24 GB VRAM) so system instructions are not truncated.

## Important Secret Notes

- Never commit `.env` to Git.
- `.env.example` is safe to commit because it contains only placeholders.
- Keep your `SECRET_KEY` safe and unchanged once personal API keys or SMTP credentials are saved in `notes.db`.
- API keys can incur usage costs depending on your configured Gemini, Cloudflare, OpenRouter, or Groq plan.

## Running the App

From the project folder with the virtual environment activated:

```powershell
python run.py
```

`run.py` launches Uvicorn against the `app:create_app` factory:

```python
uvicorn.run("app:create_app", factory=True, host="127.0.0.1", port=5000, reload=False)
```

Open the local URL shown in the terminal:

```text
http://127.0.0.1:5000
```

### Additional entry points

| Task | Command |
| --- | --- |
| Dev / local ASGI server | `python run.py` |
| Direct Uvicorn invocation | `uvicorn "app:create_app" --factory --host 127.0.0.1 --port 5000` |
| Rebuild ChromaDB from `notes.db` | `python sync.py` |
| Alembic CLI (migrations, status, etc.) | `alembic <command>` |
| Production (Uvicorn / Gunicorn ASGI) | `uvicorn "app:create_app" --factory --host 0.0.0.0 --port 8000 --workers 1` |

Note: Keep `--workers 1` when running with SQLite and the built-in APScheduler so scheduled maintenance jobs do not run duplicated across processes.

## Database Setup

The app uses SQLite, configured in `app/config.py` and resolved in `app/core/database.py`:

```python
# app/config.py
class Config:
    SQLALCHEMY_DATABASE_URI = "sqlite:///notes.db"
```
`resolve_database_url()` resolves relative SQLite URIs under the project's `instance/` folder:

```text
instance/notes.db
```

On every SQLite connection, `app/core/database.py` enables Write-Ahead Logging (`PRAGMA journal_mode=WAL;`) and a 30-second busy timeout (`PRAGMA busy_timeout=30000;`) so concurrent APScheduler jobs, FastAPI `BackgroundTasks`, and web requests do not hit lock errors.

### Managing Schema Changes with Alembic

This repository uses Alembic directly via the root `alembic.ini` (`script_location = migrations`) and `migrations/env.py`. Alembic solely manages table creation and schema evolution (`create_app()` does not call `Base.metadata.create_all()`).

Run all commands from the project folder with the virtual environment activated. On a brand-new install (with no `instance/notes.db` yet) as well as when pulling new migrations on an existing database, run:

```powershell
alembic current
alembic upgrade head
```

`alembic upgrade head` builds `instance/notes.db` cleanly from scratch on fresh installs or applies any pending revisions to an existing database. Back up `instance/notes.db` before upgrading an existing database with important data.

After changing a SQLAlchemy model in `app/models.py`, generate a revision, inspect it, and apply it:

```powershell
alembic revision --autogenerate -m "describe the schema change"
alembic upgrade head
```

The generated file is placed in `migrations/versions/`. Check the generated `upgrade()` and `downgrade()` operations, commit that file with the model change, and do not edit an already-applied migration in a shared environment. To move back one revision during local development:

```powershell
alembic downgrade -1
```

## OCR and Imported Diagrams

PDF, DOCX, and image/camera uploads are processed through the unified section-wise extraction pipeline in `app/services/extraction_service.py`, producing an ordered sequence of `Region(text | diagram)` blocks in human reading order:

- **Digital PDFs** — `pymupdf` (`get_text("dict")`) extracts text blocks, raster images, and clustered vector drawings (`>60×60 pt`), sorted with spanning-band and vertical column-gutter detection so multi-column papers and full-width figures never interleave.
- **Scanned PDFs & Camera Photos** — PDF pages with `< 30` non-whitespace characters (or `> 15%` garbled `\ufffd`) are rendered at **200 DPI**, and camera photos (with EXIF orientation transpose) are packed into **19 MB base64** batches (up to 45 MB client / 50 MB server limit, with no photo count cap). When **Google Gemini** is selected for the **Note & Study Engine**, multimodal OCR (`detect_regions`, `max_output_tokens=32768`) detects `box_2d` coordinates (`0–1000`) for diagrams and transcribes text/LaTeX inline; `Pillow` crops each diagram with 15px padding, with recursive half-batch splitting and `pytesseract` fallback when unavailable or on error.
- **DOCX Files** — `word/document.xml` is walked sequentially to preserve inline images (`a:blip` / `v:imagedata`, skipping duplicate `<mc:Fallback>` blocks) and convert Word tables (`w:tbl`) into Markdown pipe tables.

Extracted diagrams are saved as PNG `Diagram` records and inserted **inline** at their exact reading-order position as `![Diagram](/diagram_image/<id>.png)`, where they can be reopened in Draw.io or used as visual context for AI note actions.

## AI Note Formatting for Uploads

Because `extraction_service.py` already places diagrams inline during extraction, `format_note_content` (`app/services/note_service.py`) runs a **text-only Note & Study Engine** formatting pass (using the configured Gemini, Cloudflare, or OpenAI-compatible provider) to polish paragraph walls, headings, lists, and tables before saving.

### What the pass does

1. **Prepares the input** — each inline diagram URL (`![Diagram](/diagram_image/N.png)`) is replaced with a machine-parseable placeholder `%%__DIAGRAM_N__%%` (no image attachments are needed since diagrams are already positioned inline).
2. **Calls the Note & Study Engine** with the placeholder text using `NOTE_FORMATTING_PROMPT` (`prompts.py`) and the `format_note` action in `ask_gemini`.
3. **Validates the output** — the returned markdown must:
   - Preserve every original placeholder in place (any missing ones are appended at the end)
   - Not introduce new placeholder IDs (invented ones are dropped on rehydration)
   - Keep word count within **5%** of the original (larger drift → discard AI output)
4. **Rehydrates** — each `%%__DIAGRAM_N__%%` becomes `![Diagram](/diagram_image/N.png)` again, then `associate_diagrams_with_note` links the diagrams to the note.
5. **Falls back safely (and rolls back on timeout)** — non-timeout AI errors, empty responses, or failed validations fall back to the original extracted text as-is. However, if an OCR batch (`detect_regions`) or `format_note_content` times out (`AITimeoutError`) or is cancelled, `/upload_note_file` aborts and rolls back without saving the `Note` or any staged `Diagram` rows (`504` / NDJSON `error`).

### When it runs

The pass is **gated** to keep AI cost and latency reasonable:

| Condition | Behavior |
| --- | --- |
| No diagrams **and** note is under 800 characters | Skipped — no layout win |
| Note exceeds 40,000 characters | Skipped — chunked formatting is future work |
| Everything else | Runs the Note & Study Engine formatting pass |

Mermaid conversions (`/save_mermaid_notes`) are **not** reformatted — Mermaid content was already generated by the AI in the correct place, so a second pass would add cost with no benefit.

### Why the output is safe

The word-drift tolerance catches every common AI failure: paraphrase, summary, hallucination, and silent data loss all shift word count well past 5%. Formatting legitimately shifts a few words (list reconstruction removes gluing "and"s, table rebuilding duplicates headers), which is why the tolerance isn't zero. When drift exceeds the threshold, the AI output is discarded and the user gets the unformatted extracted note — ugly but complete, never lossy.

## Diagram Restoration

When an existing saved diagram is edited, NVLearn keeps its original `xmlpng` data as a rollback snapshot before saving the new version. The editor can restore those diagram IDs through the authenticated `/restore_diagrams` endpoint. This restores the original image and clears the pending-change marker.

As a safety net, a background job checks dirty diagrams every 30 minutes. If a diagram has remained pending for more than one hour, the app automatically restores its original version. Saving the parent note associates the current diagrams with the note and clears their rollback snapshots, making the edits permanent. Draft diagrams that were created in the editor but removed before the note is saved are cleaned up instead of being left orphaned.

## How to Use NVLearn

### 1. Complete First-Run Setup (`/setup`)

On your first visit, NVLearn redirects automatically to `/setup`:

- **Single-User Local Mode** (toggle off): enter an optional display name and click **Start Using NVLearn** for instant zero-password auto-login.
- **Multi-User Mode** (toggle on): create the initial admin account and choose whether to require 6-digit Gmail OTP confirmation (with optional **Test SMTP** verification). You can switch modes later under **Settings → Profile → Instance & Account Mode**.

### 2. Configure AI Keys (`/settings#ai`)

Open **Settings → AI & API Key** (`/settings#ai`) to configure your **Note & Study Engine** and **Intent Router** providers (**Google Gemini**, **Cloudflare Workers AI**, or **OpenAI-Compatible**), select or fetch models, test each connection, and set your study preferences (background metadata toggle, default practice count, **AI Response Timeout**, **Context Window**, and custom AI instructions).

### 3. Create Notes

Use `/add_note` to create notes manually. Notes support markdown-style content, and the app stores both markdown and rendered HTML.

### 4. Create and Edit Diagrams

In the note editor, click the **Diagram** button in the TipTap editor toolbar to open the Draw.io editor modal. Draw freehand sketches or design flowcharts, UML diagrams, and mind maps, and click **Save** inside Draw.io to insert the diagram directly into your note. You can click any existing diagram image inside your note at any time to re-open it in Draw.io and continue editing.

### 5. Import a PDF, DOCX, or Camera Photos

Use the file-upload or Camera capture option when creating a note to import a PDF, DOCX, or multi-photo batch (up to 45 MB in the Camera modal / 50 MB on the server). NVLearn extracts text, tables, and inline diagrams in reading order—using **Note & Study Engine** multimodal OCR (`detect_regions` when Google Gemini is configured) + Pillow cropping for scanned pages and camera photos (with `pytesseract` fallback). Review the imported text — especially text recovered from scans — before relying on it for study material.

### 6. Search Notes

Use the search bar in the navbar to find notes with keyword matching combined with vector similarity search. The search modal calls `/search/<query>` for quick JSON results, and pressing Enter opens `/search-results/<query>`.

AI note actions use semantic vector search instead of title-only matching. When you ask the assistant to summarize, explain, rewrite, edit, or extract information from existing notes, NVLearn searches your ChromaDB note vectors using the note title, tags, summary, and markdown content. For supported actions across the full notebook, the AI can use the special `all_notes` topic to process every active non-binned note instead of matching one topic.

### 7. Filter Notes by Tags

When note metadata is generated, the AI extracts tags and stores them with the note. On `/notes`, select one or more extracted tags to filter the visible notes in the browser. The tag menu prioritizes frequently used and default subject tags, with additional tags available through `More tags`.

### 8. Sort Notes

On `/notes`, use the `Sort By` menu to reorder notes in the browser without changing the database:

- `Title: A to Z`
- `Title: Z to A`
- `Recently Opened`
- `Least recently opened`

### 9. Use the AI Chat

Open `/ai-chat` and ask the assistant to help with study tasks. Example prompts:

```text
Create a note about photosynthesis.
Generate flashcards from my biology notes.
Make a quiz from my latest chemistry note.
Find my notes about recursion.
Summarize my note about databases.
Edit my note about photosynthesis to make it simpler.
Summarize all my notes.
```

### 10. Practice and Analytics

Generated flashcards and quizzes open in their own views. Save the ones you want to keep.

Saved practice material appears in:

```text
/practice-hub
```

Note: only saved quizzes and saved flashcard sets appear in Practice Hub.

Flashcard sessions track which cards are marked **Needs Review**. Saving the set stores its review ratio, and the home page prioritizes up to five saved sets with the highest ratios.

Quizzes work differently from flashcards: completing a quiz shows a score summary, and **Save Quiz** both keeps the quiz and records that completed attempt. Retaking a saved quiz and saving again adds another attempt to its history. The Practice Hub displays quiz analytics when attempts are available, including all-time and most-recent-five averages for correct, incorrect, and unanswered questions. It also breaks these metrics down by relevant quiz tags so you can compare performance across subjects.

### 11. Study Break Reminders (`Settings → Breaks`)

NVLearn includes built-in break reminders to help prevent fatigue during long study sessions. Open `/settings/#breaks` to toggle reminders on or off, set your active **Study Interval** (`5–180` minutes, default `25`), adjust **Break Duration** (`1–30` minutes, default `1`), and toggle the soft offline chime.

When a break triggers, a non-destructive overlay pauses interaction without clearing any open note, Draw.io diagram, or quiz. You can rest for the countdown, click **Skip Break**, or follow the footer link back to **Settings → Breaks**.

## Main Routes

All routes and URL paths preserve backward compatibility across bookmarks and JavaScript `fetch()` calls. Feature `APIRouter` modules are mounted without prefixes (and `settings` keeps its `/settings` prefix).

| Route | Purpose |
| --- | --- |
| `/` | Home page and recent notes |
| `/notes` | All active notes |
| `/add_note` | Add a note |
| `/edit/<note_id>` | Edit a note |
| `/move_to_bin/<note_id>` | Move note to bin |
| `/note-bin` | View deleted notes |
| `/restore/<note_id>` | Restore a note |
| `/delete/<note_id>` | Permanently delete a note |
| `/upload_note_file` | Upload a PDF, DOCX, image, or text file as a new note |
| `/save_diagram` | Create or update diagram asset |
| `/diagram_image/<diagram_id>.png` | Serve rendered PNG diagram image binary |
| `/diagram_data/<diagram_id>` | JSON endpoint for raw diagram data URI |
| `/restore_diagrams` | Roll back dirty diagram snapshots |
| `/cleanup_draft_diagrams` | Delete unsaved draft diagrams |
| `/setup` | First-run single-user vs. multi-user instance setup wizard |
| `/setup/test-smtp` | Verify Gmail SMTP credentials (`POST` JSON) |
| `/register` | Register account (with optional 6-digit OTP verification) |
| `/login` | Login (with optional 6-digit OTP verification) |
| `/logout` | Logout |
| `/settings/` | Settings page (**Profile**, **AI & API Key**, **Breaks**) |
| `/settings/save-ai-role` | Save provider, model, & encrypted credentials for `note` or `router` role (`POST` JSON) |
| `/settings/fetch-role-models` | Discover or list available models for a role provider (`POST` JSON) |
| `/settings/test-ai-role` | Verify provider credentials & model for `note` or `router` role (`POST` JSON) |
| `/settings/remove-ai-role` | Clear saved credentials & model selection for `note` or `router` role (`POST` JSON) |
| `/settings/save-ai-preferences` | Save auto-metadata, custom instructions, practice count, timeout, and context window (`POST` JSON) |
| `/settings/save-break-preferences` | Save study break reminder preferences (`POST` JSON) |
| `/settings/update-instance-auth` | Admin endpoint to switch account mode & SMTP settings (`POST` JSON) |
| `/search/<query>` | JSON search endpoint |
| `/search-results/<query>` | Search results page |
| `/ai-chat` | AI assistant page |
| `/ai-response` | AI assistant API endpoint (`POST` JSON or `Accept: application/x-ndjson` stream) |
| `/ai/cancel` | Cancel an in-flight AI request owned by the current user (`POST` JSON) |
| `/api/chat/sessions` | List saved chat sessions for the current user |
| `/api/chat/sessions/<session_id>` | Load (`GET`) or delete (`DELETE`) a saved chat session |
| `/api/chat/sessions/<session_id>/rename` | Rename a saved chat session (`POST`) |
| `/save_mermaid_notes` | Persist AI-converted Mermaid diagrams |
| `/mark_mermaid_pending` | Flag notes for background Mermaid conversion |
| `/get_pending_mermaid_notes` | Fetch notes needing Mermaid conversion |
| `/flashcards/<flashcard_id>` | View generated flashcards |
| `/save-flashcards/<flashcard_id>` | Save flashcard set |
| `/rename-flashcards/<flashcard_id>` | Rename an owned flashcard set (`POST` JSON) |
| `/delete-flashcards/<flashcard_id>` | Delete flashcard set |
| `/quiz/<quiz_id>` | Take generated quiz |
| `/save-quiz/<quiz_id>` | Save quiz score |
| `/rename-quiz/<quiz_id>` | Rename an owned quiz (`POST` JSON) |
| `/practice-hub` | Saved flashcards and quizzes |
| `/quiz-attempts/<quiz_id>` | Quiz attempt history for a saved quiz |
| `/about` | About page |

## Background Jobs

The app starts an APScheduler background scheduler inside `create_app()` (implemented in `app/jobs.py`) when `run.py` starts the app.

It has four interval jobs:

- Every 10 minutes, generate metadata for notes whose metadata is missing or invalid.
- Every 10 minutes, delete one oldest unsaved flashcard set.
- Every 3 hours, delete all unsaved quizzes that are more than 5 hours old.
- Every 30 minutes, restore diagram edits that have been pending for more than one hour.

Generated flashcards are temporary until saved and may be removed by the next flashcard cleanup run. Generated quizzes are temporary until saved and are eligible for removal after five hours. Saved flashcards and quizzes are not removed by these cleanup jobs.

## Rate Limiting

NVLearn protects auth, OTP, SMTP, AI, upload, and settings-test endpoints with an in-memory **Sliding Window Counter** rate limiter (`app/core/rate_limit.py`).

### How It Works

- Each `(bucket, key)` tracks `(curr_window, prev_count, curr_count, window_seconds)` using `time.monotonic()` (immune to OS clock jumps) protected by a `threading.Lock()`.
- Estimated usage blends the previous and current windows: `estimated = prev_count * ((window_seconds - elapsed) / window_seconds) + curr_count`.
- Blocked (`429`) attempts do **not** increment `curr_count`, so retrying early never extends your lockout.
- Periodic cleanup runs every 256 checks to evict keys idle for `>= 2` windows.
- Counters live in memory per process, reset on app restart, and assume `--workers 1` (matching APScheduler). Rate limiting can be toggled via `Config.RATE_LIMIT_ENABLED` (`True` by default) in `app/config.py`.

### Protected Routes

| Route | Key | Limit | `429` Response |
| :--- | :--- | :--- | :--- |
| `POST /login` (credentials, multi-user) | `ip + email` and `ip` | `5 / 300s` per pair; `20 / 300s` per IP | `flash()` + rendered `login.html` (`429` + `Retry-After`) |
| `POST /register` (new account, multi-user) | `ip` | `5 / 3600s` | `flash()` + rendered `register.html` (`429` + `Retry-After`) |
| `POST /login` & `POST /register` (6-digit OTP step) | `ip + pending_email` | `5 / 600s` | `flash()` + rendered `login.html` / `register.html` (`429` + `Retry-After`) |
| `POST /setup/test-smtp` | `ip` | `5 / 300s` | JSON `429` + `Retry-After` |
| `POST /ai-response` | `user_id` | `15 / 60s` | JSON `429` + `Retry-After` (checked after non-empty prompt check, before `StreamingResponse`) |
| `POST /upload_note_file` | `user_id` | `5 / 60s` | JSON `429` + `Retry-After` (checked before reading files or starting OCR/stream) |
| `POST /settings/test-ai-role` | `user_id` | `10 / 60s` | JSON `429` + `Retry-After` |
| `POST /settings/fetch-role-models` | `user_id` | `10 / 60s` | JSON `429` + `Retry-After` |

### Extra Protections & UX

- **OTP Hard Cap (`app/services/auth_service.py`)**: After `5` wrong 6-digit guesses on an active OTP, `_verification_is_valid()` clears the pending verification session (`_clear_pending_auth`) so rotating IPs cannot brute-force a code.
- **AI Chat Cooldown & Single Failure Bubble (`static/js/script.js`)**: On `/ai-chat`, a `429` sets a client-side `rateLimitUntil` lock (preserved across chat switches), updates `#activeAiFailureBubble` (`Retry in Ns`) in place, keeps `#user-input` editable so drafts aren't lost, and blocks extra `/ai-response` calls until cooldown finishes. Auth forms (`/login`, `/register`) render the server `429` response directly without a client-side countdown.
- **Separate from Provider Quotas**: NVLearn's per-route limits are independent of upstream BYOK provider quotas (such as Google Gemini RPM/RPD limits and `"auto"` model cooldowns in `ai_service.py`).

## Vector Search

NVLearn uses ChromaDB for local semantic note search in AI note-action workflows, including AI edit-note actions.

Vector data is stored locally at:

```text
instance/chroma_db/
```

Each user gets a separate Chroma collection named like:

```text
user_<user_id>_notes
```

When a note is created, edited, or restored, the app upserts the note into ChromaDB. When a note is moved to the bin or permanently deleted, the app removes that note from ChromaDB. To rebuild the vector store from SQLite — for example after copying a database to another machine — run `python sync.py`.

The vector document includes:

- note title
- metadata tags
- metadata summary
- markdown note content

By default, vector results are filtered with a cosine-distance threshold in `vector_store.py`. Requests routed with the `all_notes` topic bypass vector matching and load every active note for supported whole-notebook actions.

## Troubleshooting

### App starts, but registration or login emails fail

Check:

- Your Gmail address and App Password in `/setup` or **Settings → Profile → Instance & Account Mode** (click **Test SMTP** to verify).
- Fallback `EMAIL` / `APP_PASSWORD` values in `.env` if SMTP was not configured through the UI.
- Gmail App Passwords are enabled (with 2FA active on the Google account).
- The SMTP server and port in `email_service.py` (`smtp.gmail.com:587`) match your email provider and sign-in is not blocked.

### AI chat responds with errors

Check:

- Open **Settings → AI & API Key** (`/settings#ai`) and verify both **Note & Study Engine** and **Intent Router** show configured credentials and a valid selected model (click **Test Connection** on each card).
- If using **Cloudflare Workers AI**, confirm your Account ID is accurate and the API Token has **Workers AI - Read** and **Workers AI - Edit** permissions.
- If using **OpenAI-Compatible** (such as local Ollama), verify the local server is running at the configured Base URL (e.g. `http://localhost:11434/v1`), increase **AI Response Timeout** in Settings if the model times out while cold-loading, and keep **Context Window** aligned with your model's context length.
- If using **Google Gemini**, confirm the API key is valid and has quota; note that multimodal OCR diagram extraction (`detect_regions`) runs via the **Note & Study Engine** when **Google Gemini** is selected (and falls back to `pytesseract` otherwise).
- In Gemini `"auto"` mode, if a model hits a `429` rate limit (`PerMinute` or `PerDay`), `ai_service.py` automatically blacklists the throttled `(key, model)` pair and routes to another discovered Gemini model, or returns a rate-limit notice if all models for that key are exhausted.

### Practice Hub does not show a quiz

Only saved quizzes appear in Practice Hub. After taking a quiz, click `Save Quiz` on the quiz summary screen; this also records the attempt used by the analytics page. Unsaved quizzes can be cleaned up after five hours.

### Database looks empty

The SQLite database is stored relative to the project `instance/` directory. Check:

```text
instance/notes.db
```

If this file is missing, run `alembic upgrade head` to initialize a fresh database.

### I copied a database, but semantic search cannot find notes

`notes.db` stores the notes, while `instance/chroma_db/` stores the local vector index separately. With `.env` configured, rebuild the index from the copied database:

```powershell
python sync.py
```

Only active notes are indexed; notes in the bin are intentionally excluded. The command may use embedding-service quota and should be run only when the index needs rebuilding.

### A database migration fails or a column is missing

Check the current revision, verify schema status, and apply pending migrations:

```powershell
alembic current
alembic check
alembic upgrade head
```

For an important local SQLite database, first copy `instance/notes.db` (and any `-wal`/`-shm` files) somewhere safe. If a generated migration is wrong, correct the migration before it is applied; do not delete or rewrite a migration that has already been used by another environment.

### OCR output is incomplete or inaccurate

Tesseract OCR (`pytesseract`) runs as a local fallback for scanned PDF pages without sufficient extractable text and for camera photos when Google Gemini vision OCR (`detect_regions`) is unavailable or errors. Use a higher-quality, correctly oriented scan with clear contrast, then review the imported note. Digital PDFs that already contain selectable text bypass the OCR fallback.

- **`TesseractNotFoundError`**: Install the native Tesseract OCR engine (see **Installation Guide → Step 8**), confirm `tesseract --version` works in a new terminal window, or set `pytesseract.pytesseract.tesseract_cmd` to the full executable path.

### Requests return `429 Too Many Requests`

- **Wait for `Retry-After`**: Respect the seconds shown in the error message or `Retry-After` header — blocked attempts do not extend the window, and repeating requests early continues returning `429`.
- **NVLearn vs. Upstream Provider `429`**: A `429` with a `Retry-After` header on `/login`, `/register`, `/setup/test-smtp`, `/ai-response`, `/upload_note_file`, or `/settings/*` comes from NVLearn's `SlidingWindowCounterLimiter`. Upstream provider quota limits (such as Gemini RPM/RPD limits) are handled separately in `ai_service.py`.
- **Local Development**: Restarting Uvicorn clears all in-memory counters, and per-route limits can be adjusted directly in `app/auth/routes.py`, `app/ai/routes.py`, `app/uploads/routes.py`, and `app/settings/routes.py` (or disabled via `Config.RATE_LIMIT_ENABLED = False` in `app/config.py`).

### Vector search does not find expected notes

Check:

- `chromadb` is installed from `requirements.txt`.
- The app has write access to `instance/chroma_db/`.
- Notes have been created, edited, restored, or rebuilt with `python sync.py`.
- The distance threshold in `vector_store.py` is not too strict for your note content.
- The note is not in the bin, because binned notes are removed from vector search.

### Uploaded PDF or DOCX came back unformatted

The AI formatting pass (`format_note_content`) is best-effort via the **Note & Study Engine** for non-timeout errors: if the configured provider returns a non-timeout error, drops placeholders, invents placeholder IDs, or drifts word count by more than 5%, the original OCR text is used instead. (Timeouts and cancellations abort the upload and roll back without saving a note.) Check the terminal for a log line beginning with `[format_note_content]`:

- `Skipping — no diagrams and note is short` — expected for small, diagram-free uploads.
- `Skipping — note is N chars (max 40000)` — the note exceeds the formatting cap; chunked formatting is not yet implemented.
- `Word drift X% (before → after); returning original` — **Note & Study Engine** paraphrased too much. Retry the upload or tighten the prompt in `prompts.py`.
- `AI error type=...; returning original` — **Note & Study Engine** or network failure on a non-timeout error. Retry.
- `AI dropped placeholders [...]` — **Note & Study Engine** lost a diagram marker. The missing diagrams were re-appended at the end; the note is intact but layout may be imperfect.

### Uploads are slow

Digital PDFs and DOCX files extract locally without vision API calls, while scanned PDF pages and camera photos batch up to 19 MB base64 per vision call (`detect_regions` via Google Gemini, or `pytesseract` fallback) before running the text-only `format_note_content` pass on the configured **Note & Study Engine**. Uploads without diagrams that are under 800 characters skip the formatting pass entirely and return immediately.

### `database is locked` errors under load

WAL mode with a 30-second `busy_timeout` is enabled by default. If you still see `database is locked`, check:

- Multiple processes are writing to the same `notes.db` (for example, two dev servers running). Stop the extra instance.
- A long-running transaction is holding the write lock. Check `app/jobs.py` for any job that runs longer than 30 seconds.
- The filesystem does not support WAL (some network filesystems). Move `notes.db` to a local disk.

### CSS or JavaScript changes do not appear

Static assets are served directly by Starlette's `StaticFiles` mounted at `/static` in `app/__init__.py` (no custom cache-control header middleware is applied). If a browser serves stale styles or scripts, perform a hard refresh (`Ctrl+Shift+R`) or enable **Disable cache** in browser DevTools while developing.

## Development Notes

### Where code lives

- **`run.py`** — entrypoint launching `uvicorn.run("app:create_app", factory=True, ...)`
- **`app/__init__.py`** — `create_app()` FastAPI factory, Starlette `SessionMiddleware`, `X-Flash-Messages` header middleware, `/setup` & single-user auth middleware, APScheduler `lifespan`, and HTTP error handlers
- **`app/config.py`** — all constants and app config (`SECRET_KEY`, DB URI, verification TTL, cooldown, `MAX_CONTEXT_TOKENS`, `AI_REQUEST_TIMEOUT`, `DEFAULT_TAGS`)
- **`app/core/`** — FastAPI infrastructure (`database.py`, `auth.py`, `flash.py`, `templates.py`, `csrf.py`, `rate_limit.py`, `ai_cancel.py`, `security.py`, `context.py`)
- **`app/extensions.py`** — APScheduler instance and declarative `Base` re-export
- **`app/models.py`** — every SQLAlchemy model (`Note`, `User`, `SystemConfig`, `Flashcard`, `Quiz`, `QuizAttempt`, `Diagram`, `ChatSession`, `ChatMessage`)
- **`app/jobs.py`** — four APScheduler maintenance jobs plus `run_post_save_note_tasks` for FastAPI `BackgroundTasks`
- **`app/services/`** — business logic reused by routes and background workers:
  - `auth_service.py` — 2FA session helpers
  - `diagram_service.py` — diagram linking, multimodal preparation
  - `extraction_service.py` — section-wise PDF/DOCX/image OCR + inline diagram localization
  - `metadata_service.py` — AI metadata generation and normalization
  - `note_service.py` — vector search, chunking, per-user context window (`get_user_context_window`), token trimming, batch summaries, AI note formatting
- **`app/<feature>/`** — modular FastAPI `APIRouter` packages grouped by feature:
  - `main/` — home, about
  - `auth/` — `/setup`, `/setup/test-smtp`, register, login, logout
  - `notes/` — CRUD, bin, search, Mermaid, instant `BackgroundTasks` metadata/vector updates
  - `uploads/` — async PDF/DOCX/multi-photo camera ingestion (`asyncio.to_thread` + `BackgroundTasks`)
  - `diagrams/` — save, restore, image serving
  - `ai/` — chat + async multi-action orchestrator
  - `chat/` — persistent chat session list, get, rename, delete
  - `practice/` — flashcards, quizzes, analytics
  - `settings/` — Profile, instance auth controls, Break Reminders, role-based BYOK AI settings (`routes.py`), and Fernet encryption (`crypto.py`)
- **`ai_service.py`** — strict BYOK routing for **Note & Study Engine** and **Intent Router** across **Google Gemini**, **Cloudflare Workers AI**, and **OpenAI-compatible** endpoints (`/v1/chat/completions`, `/v1/models`), Gemini `"auto"` model discovery & rate-limit cooldowns, and per-user timeout handling
- **`email_service.py`** — dynamic SMTP credential resolution (`SystemConfig` with `.env` fallback), SMTP tester, and verification email helpers
- **`utils.py`** — pure helpers (math-protected `md_to_html`, 2FA codes, greetings)
- **`prompts.py`** — AI prompt templates
- **`vector_store.py`** — ChromaDB client and sync
- **`templates/base.html`** — shared layout, TipTap editor + Equation modal, Draw.io + background Mermaid worker, break reminder overlay
- **`static/js/script.js`** — main client behavior, `window.fetch` flash-header interceptor, break timer controller, and Markdown/MathJax renderer
- **`static/js/nvlearn-eraser.js`** — native Draw.io `.geToolbar` Vector Eraser (`E`) plugin placed next to Freehand (`X`) with theme-aware active state, cursor, and scrub highlight
- **`static/js/tiptap-bundle.js`** — local offline-ready TipTap v3 + KaTeX + lowlight bundle
- **`tests/`** — pytest suite, fixtures (`conftest.py`), and coverage tests

### Adding a new endpoint

Add a route to the relevant `app/<feature>/routes.py` using `@router.get(...)` / `@router.post(...)` and a unique `name`. Reference it in Jinja via `url_for`:

```python
# app/notes/routes.py
@router.get("/my_endpoint", response_class=HTMLResponse, name="my_endpoint")
def my_endpoint(request: Request, current_user: User = Depends(require_user)):
    ...
```

```jinja
{# in a template #}
<a href="{{ url_for('notes.my_endpoint') }}">Go</a>
```

### Adding a new feature (`APIRouter`)

1. Create `app/myfeature/routes.py`:

   ```python
   from fastapi import APIRouter, Request
   from fastapi.responses import HTMLResponse
   from ..core.templates import render_template

   router = APIRouter()

   @router.get("/myfeature", response_class=HTMLResponse, name="myfeature_index")
   def myfeature_index(request: Request):
       return render_template(request, "myfeature.html")
   ```

2. Export `router` in `app/myfeature/__init__.py`:

   ```python
   from .routes import router

   __all__ = ["router"]
   ```

3. Register it in `app/__init__.py` inside `create_app()`:

   ```python
   from .myfeature import router as myfeature_router
   app.include_router(myfeature_router)
   ```

### Writing tests

The test suite lives in `tests/` and uses an in-memory `StaticPool` SQLite database (`sqlite:///:memory:`) with `CSRF_ENABLED = False`, overriding `get_db` on the FastAPI app so tests never touch `instance/notes.db` or send real emails. Shared fixtures (`app`, `client`, `db`, `user`, `other_user`, `logged_in_client`) live in `tests/conftest.py`, where `client` and `logged_in_client` wrap `fastapi.testclient.TestClient` and `logged_in_client` injects a signed Starlette `nvlearn_session` cookie. `pytest.ini` sets `pythonpath = .` so root-level modules (`utils`, `ai_service`) are importable from tests.

```python
# tests/conftest.py
from fastapi.testclient import TestClient
import pytest
from app import create_app
from app.config import Config
from app.core.database import Base, get_db

class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CSRF_ENABLED = False
    SECRET_KEY = "test-secret-key"

@pytest.fixture
def app():
    application = create_app(TestConfig)
    Base.metadata.create_all(bind=application.state.engine)
    yield application
    Base.metadata.drop_all(bind=application.state.engine)

@pytest.fixture
def client(app, db):
    with TestClient(app, follow_redirects=False) as c:
        yield c
```

#### Running tests

```powershell
pip install -r requirements-dev.txt
pytest
pytest tests/test_notes.py -v
pytest --cov=app --cov=utils --cov=ai_service --cov-report=term-missing
```

#### What's covered

GitHub Actions CI runs `pytest` on pushes and pull requests (175 tests across 10 test modules):

- `test_utils.py` — pure functions (`md_to_html` with LaTeX preservation, `create_code`, `get_welcome_message`), offline template/Draw.io `ui=kennedy` & Eraser plugin checks
- `test_ai_service.py` — AI validation helpers, BYOK role routing (Gemini, Cloudflare Workers AI, OpenAI-compatible endpoints), timeout clamping & `ReadTimeout` error handling, pinned vs `"auto"` Gemini discovery
- `test_services.py` — chunking, `extract_topic_for_search`, `count_tokens`, `get_user_context_window`, `trim_messages_to_budget`
- `test_notes.py` — notes CRUD, cross-user ownership enforcement, instant `BackgroundTasks` indexing, `X-Flash-Messages` header emission, and `xmlpng` diagram save/restore roundtrips
- `test_practice.py` — flashcard/quiz ownership, flashcard inline renaming (`POST /rename-flashcards/{id}`), and happy paths
- `test_auth.py` — register/login/logout with mocked email, first-run `/setup`, single-user auto-login, and CSRF enforcement
- `test_ai.py` — AI orchestrator, per-action timeout / NDJSON streaming / `/ai/cancel` rollback, Break Reminders persistence/validation, and Settings AI role endpoints covering Gemini, Cloudflare Workers AI, and OpenAI-compatible routing, model discovery, timeout/context preferences, and error masking
- `test_chats.py` — persistent chat session list/get/rename/delete, ownership checks, and `/ai-response` history loading & persistence
- `test_extraction.py` — single-column, two-column, and spanning-figure digital PDF reading order, DOCX inline images/tables/`<mc:Fallback>` deduplication, byte-budget camera batching (>8 photos), diagram `Pillow` cropping, Tesseract fallback, and upload timeout rollback
- `test_rate_limit.py` — `SlidingWindowCounterLimiter` weighted overlap math, boundary smoothing, window shifting, key eviction, login/OTP/AI/upload `429` route limits, OTP 5-guess invalidation, and non-persistence of error/rate-limit `ChatMessage` rows

Pure functions are tested directly. Route ownership tests assert both the response and that the DB state is unchanged (to catch mutate-before-check bugs), and external AI/SMTP calls are always monkeypatched.

## Production Notes

This project is structured around an ASGI application factory (`app:create_app`). Before deploying publicly, consider:

- **ASGI server** — run Uvicorn against the factory: `uvicorn "app:create_app" --factory --host 0.0.0.0 --port 8000`. Do not use `reload=True` in production.
- **Secret key** — `Config.SECRET_KEY` reads from `os.environ.get("SECRET_KEY")`; set a persistent value in your deploy environment so sessions and encrypted keys survive restarts.
- **Database** — for multi-worker production deployments, replace SQLite (`instance/notes.db`) with PostgreSQL by setting `SQLALCHEMY_DATABASE_URI` and running background jobs in a single dedicated worker process.
- **Rate Limiting & Reverse Proxies** — `get_client_ip()` reads `request.client.host` directly without trusting arbitrary `X-Forwarded-For` headers; configure trusted proxy middleware if deploying behind a reverse proxy, and use a shared store (e.g., Redis) instead of in-memory counters if scaling beyond `--workers 1`.
- **HTTPS cookies** — enable `https_only=True` on Starlette `SessionMiddleware` when serving behind TLS.
- **CSRF for JSON endpoints** — session-backed CSRF protects HTML forms (`csrf_token(request)`); JSON POST routes (`/ai-response`, `/save_diagram`, etc.) should enforce same-origin checks or a CSRF header token when exposed publicly.