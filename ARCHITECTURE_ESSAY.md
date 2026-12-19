# NVLearn Architecture Essay: From Flask to FastAPI

NVLearn is a local-first, Bring-Your-Own-Key (BYOK) AI study companion built to turn passive notes, PDFs, Word documents, and handwritten camera photos into active revision material (formatted Markdown notes with inline diagrams and KaTeX math, flashcards, quizzes, and semantic search). Originally built on Flask, NVLearn was migrated to **FastAPI + Uvicorn + Starlette** while keeping every URL path, database table, Alembic migration revision, and frontend interaction intact.

This essay walks through every subsystem in NVLearn from the perspective of a developer who already knows the original Flask design and wants to understand *how* and *why* the FastAPI architecture works the way it does—backed by verbatim code from the repository.

---

## 1. System Overview & Architecture Map

### End-to-End Request Lifecycle

In Flask, incoming HTTP requests are handled synchronously by WSGI workers using thread-local proxies (`request`, `session`, `current_app`, `g`, `current_user`) and a scoped `db.session` tied to the application context. In FastAPI, NVLearn runs on **ASGI** (`uvicorn`) using Starlette's middleware stack, explicit `Depends(...)` dependency injection for database sessions and authenticated users, `contextvars` for deep helper resolution, `asyncio.to_thread(...)` for blocking AI/OCR I/O, and FastAPI `BackgroundTasks` for post-response indexing.

### Flask-to-FastAPI Component Mapping

| Subsystem | Original Flask Implementation | Current FastAPI / Starlette Implementation | Key Behavioral Difference |
| :--- | :--- | :--- | :--- |
| **App Factory** | `Flask(__name__)` in `app/__init__.py` | `FastAPI(title="NVLearn", lifespan=lifespan)` in `app/__init__.py` | ASGI app with explicit `lifespan` startup/shutdown hooks |
| **Dev Server** | `app.run(debug=True, use_reloader=False)` | `uvicorn.run("app:create_app", factory=True, ...)` in `run.py` | ASGI event loop supporting `async def` routes and `asyncio.to_thread` |
| **Modular Routing** | `Blueprint("notes", __name__)` + `app.register_blueprint()` | `APIRouter()` + `app.include_router()` | Route parameters are typed (`note_id: int`); nested routers use `_IncludedRouter` |
| **Database Session** | Global `db.session` (`Flask-SQLAlchemy` scoped session) | `SessionLocal` + `Depends(get_db)` generator (`yield db`) in `app/core/database.py` | Explicit per-request session lifecycle with guaranteed `close()` |
| **Migrations** | `Flask-Migrate` (`flask db upgrade`) | Standalone `alembic.ini` + `migrations/env.py` (`alembic upgrade head`) | No `flask.current_app`; reads `Base.metadata` and `resolve_database_url()` directly |
| **Auth & Sessions** | `Flask-Login` (`login_user`, `current_user`, `@login_required`) | Starlette `SessionMiddleware` (`nvlearn_session`) + `Depends(require_user)` in `app/core/auth.py` | HTML routes redirect `302` to `/login`; JSON/API routes raise `HTTPException(401)` |
| **Forms & CSRF** | `Flask-WTF` (`FlaskForm`, `form.hidden_tag()`) | `Form(...)` parameters + session-backed `csrf_token()` in `app/core/csrf.py` | Explicit HTML inputs and `require_csrf(request, csrf_token)` |
| **Flash Messages** | `flash()` + `get_flashed_messages()` | `app/core/flash.py` + `flash_header_middleware` (`X-Flash-Messages`) | Supports both `303` redirects and no-reload `fetch()` toasts |
| **Templates** | Flask `render_template()` with implicit globals | `Jinja2Templates` + `render_template(request, ...)` in `app/core/templates.py` | Shims Flask `url_for(endpoint, filename=...)` and `current_user` |
| **Background Work** | Synchronous in-request calls + `APScheduler` | FastAPI `BackgroundTasks` (`run_post_save_note_tasks`) + `APScheduler` in `lifespan` | Notes return `303` immediately while metadata & ChromaDB run after response |
| **Testing** | `app.test_client()` + `app.app_context()` | `fastapi.testclient.TestClient` + `app.dependency_overrides[get_db]` | In-memory `StaticPool` SQLite DB and signed Starlette test cookies |

### System Architecture Diagram

```text
Browser (TipTap v3, KaTeX, MathJax v3, Draw.io ui=kennedy, Break Timer)
   │
   │  HTTP / fetch() (with X-Requested-With: fetch)
   ▼
run.py ──► Uvicorn ASGI Server ──► app:create_app()
                                       │
   ┌───────────────────────────────────┴───────────────────────────────────┐
   │ Middleware Stack (Outer ──► Inner)                                    │
   │  1. SessionMiddleware (signs/reads `nvlearn_session` cookie)          │
   │  2. request_context_and_auth_middleware (opens DB, /setup guard,      │
   │     loads `request.state.user`, sets ContextVars, closes DB)          │
   │  3. flash_header_middleware (pops `_flashes` ──► X-Flash-Messages)    │
   └───────────────────────────────────┬───────────────────────────────────┘
                                       │
                                       ▼
                     Feature APIRouters (`app/<feature>/routes.py`)
         main | auth | notes | uploads | diagrams | ai | chat | practice | settings
                                       │
          ┌────────────────────────────┼────────────────────────────┐
          ▼                            ▼                            ▼
   FastAPI Depends()            asyncio.to_thread()        BackgroundTasks + APScheduler
   - get_db()                   - extraction_service.py    - run_post_save_note_tasks()
   - require_user()             - ai_service.py            - generate_meta_data() (10m)
   - require_admin()            - vector_store.py          - cleanup/rollback jobs
          │                            │                            │
          └────────────────────────────┴────────────────────────────┘
                                       │
                    ┌──────────────────┴──────────────────┐
                    ▼                                     ▼
        SQLite (`instance/notes.db`)          ChromaDB (`instance/chroma_db/`)
        WAL mode + 30s busy_timeout           Per-user `user_<id>_notes` collections
```

---

## 2. Application Entrypoint, Lifespan & Middlewares

### Entrypoint (`run.py`) and Configuration (`app/config.py`)

In Flask, `run.py` imported `app = create_app()` at module import time and called `app.run(...)`. In FastAPI, `run.py` passes the factory import string `"app:create_app"` with `factory=True` to Uvicorn:

```python
# run.py
import uvicorn

if __name__ == "__main__":
    uvicorn.run("app:create_app", factory=True, host="127.0.0.1", port=5000, reload=False)
```

Using `factory=True` defers app instantiation until Uvicorn boots its event loop, which cleanly binds the `lifespan` context manager. `app/config.py` remains a plain Python `Config` class loaded via `dotenv.load_dotenv()`, defining `TESTING`, `CSRF_ENABLED`, `SECRET_KEY`, `SQLALCHEMY_DATABASE_URI = "sqlite:///notes.db"`, `MAX_CONTEXT_TOKENS`, and `AI_REQUEST_TIMEOUT`.

### Lifespan vs. `create_app()` Scheduler Startup (`app/__init__.py`)

Previously, Flask called `start_scheduler(app)` directly inside `create_app()`, and each background job entered `with app.app_context():`. In FastAPI, startup and shutdown hooks are declared in an `@asynccontextmanager` `lifespan` function passed to `FastAPI(..., lifespan=lifespan)`:

```python
# app/__init__.py
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not is_testing:
            start_scheduler(app)
        try:
            yield
        finally:
            stop_scheduler()

    app = FastAPI(title="NVLearn", lifespan=lifespan)
```

Everything before `yield` runs once when the ASGI server starts; everything in `finally:` runs on graceful shutdown (`stop_scheduler()` calls `scheduler.shutdown(wait=False)`). In tests (`TestConfig.TESTING = True`), `start_scheduler` is skipped so background intervals never race against in-memory test teardown.

### Middleware Ordering and Request Lifecycle (`app/__init__.py`)

Unlike Flask's `@app.before_request` and `@app.after_request` hooks, ASGI middlewares wrap one another like nested layers: **the last middleware added is the outermost layer** (it executes *first* on incoming requests and *last* on outgoing responses).

Because both `request_context_and_auth_middleware` and `flash_header_middleware` read and mutate `request.session`, `SessionMiddleware` **must** be added **last** so it decodes the `nvlearn_session` cookie before inner middlewares run and serializes updated session data into `Set-Cookie` after inner middlewares finish:

```python
# app/__init__.py
    # Innermost HTTP middleware: serialize session flashes onto JSON/fetch responses
    @app.middleware("http")
    async def flash_header_middleware(request: Request, call_next):
        response = await call_next(request)
        if (
            "session" in request.scope
            and request.session.get("_flashes")
            and is_fetch_or_json_request(request, response)
        ):
            flashes = request.session.pop("_flashes", [])
            if flashes:
                response.headers["X-Flash-Messages"] = json.dumps(flashes)
        return response

    # Request DB + first-run /setup guard + Single-User Local auto-login middleware
    @app.middleware("http")
    async def request_context_and_auth_middleware(request: Request, call_next):
        cfg_token = app_config_var.set(app.state.config)
        path = request.url.path or "/"
        if path.startswith("/static/"):
            try:
                return await call_next(request)
            finally:
                app_config_var.reset(cfg_token)

        db = app.state.session_factory()
        db_token = current_db_var.set(db)
        user_token = current_user_var.set(None)
        request.state.db = db
        try:
            sys_cfg = SystemConfig.get_config(db)
            user_count = db.scalar(select(func.count(User.id))) or 0

            # Case A: First-run setup required
            if user_count == 0 and not sys_cfg.setup_completed:
                if path not in {"/setup", "/setup/test-smtp"}:
                    return RedirectResponse(url="/setup", status_code=302)

            user = load_request_user(request, db)
            request.state.user = user
            if getattr(user, "is_authenticated", False):
                current_user_var.set(user)

            # Case B: Single-User Local Mode redirects /login and /register home
            if not sys_cfg.allow_separate_accounts and path in {"/login", "/register"}:
                return RedirectResponse(url="/", status_code=302)

            return await call_next(request)
        finally:
            current_user_var.reset(user_token)
            current_db_var.reset(db_token)
            app_config_var.reset(cfg_token)
            db.close()

    # Outermost middleware: Starlette cookie-backed SessionMiddleware
    secret_key = str(getattr(cfg_instance, "SECRET_KEY", None) or Config.SECRET_KEY)
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret_key,
        session_cookie="nvlearn_session",
        same_site="lax",
    )
```

Notice how `contextvars` (`current_db_var`, `current_user_var`, `app_config_var` in `app/core/context.py`) replace Flask's `current_app` and `has_request_context()`. Because Python's `asyncio.to_thread()` automatically copies the active `contextvars` context into worker threads, deep helper functions (`ai_service._resolve_user()`, `app/settings/crypto._get_fernet()`, `email_service.get_smtp_credentials()`, and `note_service.get_user_context_window()`) continue to resolve configuration and user state cleanly without importing anything from FastAPI.

### Global Exception Handlers

FastAPI separates authentication redirects from HTTP error rendering via `@app.exception_handler(...)`:
- `LoginRedirectRequired` redirects unauthenticated HTML browser requests to `/login?next=<path>` (`302`).
- `StarletteHTTPException` handles `400`, `401`, `403`, `404`, and `500`: returning masked JSON (`{"error": True, "msg": ..., "message": ...}`) when `is_api_request(request)` is true, or rendering `404.html` / `error.html` for browser navigation.
- Any unhandled `Exception` logs the full traceback server-side via `logger.exception(...)` and returns a generic masked `"An unexpected server error occurred. Please try again."` response so raw stack traces or file paths never reach the client.

---

## 3. Database Layer, SQLite Concurrency & Alembic Migrations

### Replacing `Flask-SQLAlchemy` (`app/core/database.py`)

Flask-SQLAlchemy automatically resolved relative `sqlite:///notes.db` URIs inside Flask's `instance/` directory and managed a thread-local `db.session`. In FastAPI, `app/core/database.py` implements this explicitly:

```python
# app/core/database.py
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
INSTANCE_DIR = PROJECT_ROOT / "instance"


class Base(DeclarativeBase):
    """Shared declarative base for all NVLearn SQLAlchemy models."""


def resolve_database_url(uri: Optional[str] = None) -> str:
    """Resolve Flask-style relative SQLite URIs (sqlite:///notes.db) to instance/notes.db."""
    raw = uri or Config.SQLALCHEMY_DATABASE_URI
    if not raw.startswith("sqlite:///"):
        return raw

    db_part = raw[len("sqlite:///") :]
    if db_part == ":memory:" or db_part.startswith("file:"):
        return raw

    candidate = Path(db_part)
    if candidate.is_absolute():
        return raw

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    resolved = (INSTANCE_DIR / candidate).resolve()
    return f"sqlite:///{resolved.as_posix()}"
```

In `create_engine_and_session()`, SQLite engines set `connect_args={"check_same_thread": False}` (essential in FastAPI because `async def` routes and `asyncio.to_thread` workers may touch a session across threads sequentially), and `SessionLocal` sets `expire_on_commit=False` so committed ORM attributes (such as `user.name` or `note.id`) remain readable without issuing extra queries.

Routes receive their session via `db: Session = Depends(get_db)`:

```python
# app/core/database.py
def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield the per-request SQLAlchemy Session (creating one if middleware did not)."""
    existing = getattr(request.state, "db", None)
    if existing is not None:
        yield existing
        return

    session_factory = getattr(request.app.state, "session_factory", SessionLocal)
    db = session_factory()
    token = current_db_var.set(db)
    try:
        yield db
    finally:
        current_db_var.reset(token)
        db.close()
```

### SQLite WAL Mode & `busy_timeout`

Because NVLearn runs web requests, FastAPI `BackgroundTasks`, and `APScheduler` jobs concurrently against `instance/notes.db`, default SQLite rollback-journal locking would cause `database is locked` errors. An SQLAlchemy `@event.listens_for(Engine, "connect")` listener runs on every new SQLite connection:

```python
# app/core/database.py
@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable WAL mode and a 30s busy timeout on SQLite connections to reduce lock errors."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
    finally:
        cursor.close()
```

WAL mode allows concurrent readers alongside a single writer, while `busy_timeout=30000` instructs SQLite to wait up to 30 seconds for a write lock instead of failing immediately.

### ORM Models & Standalone Alembic (`app/models.py`, `migrations/env.py`)

All nine tables (`notes`, `users`, `system_config`, `flashcards`, `quizzes`, `quiz_attempts`, `diagrams`, `chat_sessions`, `chat_messages`) inherit from `Base` using SQLAlchemy 2.0 `Mapped[...]` / `mapped_column(...)` annotations, preserving identical table names, columns, defaults, and foreign keys:
- **`User`**: Stores account credentials, `is_admin`, `note_*` and `router_*` AI provider/model/encrypted key columns, `auto_metadata_enabled`, `custom_ai_instructions`, `default_practice_count`, `ai_request_timeout`, `ai_context_window`, and `break_*` preferences, plus `@property def is_authenticated(self) -> bool: return True` (replacing `UserMixin`).
- **`SystemConfig`**: Singleton row (`id=1`) holding `setup_completed`, `allow_separate_accounts`, `require_email_confirmation`, `smtp_email`, and `smtp_app_password_encrypted`.
- **`Note` & `Diagram`**: `Note` stores Markdown, rendered HTML, JSON `meta_data`, `in_bin`, and `mermaid_needs_conversion`; `Diagram` stores `xmlpng` or PNG data URLs alongside `original_diagram_data` and `dirty_since` for edit rollback.
- **`Flashcard`, `Quiz`, `QuizAttempt`**: Study artifacts and per-attempt scoring history (`cascade="all, delete-orphan"`).
- **`ChatSession`, `ChatMessage`**: Ordered conversation persistence (`order_by="ChatMessage.created_at"`).

With `Flask-Migrate` removed, a root `alembic.ini` (`script_location = migrations`) points Alembic to `migrations/env.py`, which imports `app.models`, sets `target_metadata = Base.metadata`, resolves the DB URL via `resolve_database_url()`, and runs migrations with `render_as_batch=True` (required for SQLite `ALTER TABLE` operations).

---

## 4. Two-Mode Authentication, Gmail OTP & Credential Encryption

### Single-User Local Mode vs. Multi-User Mode (`app/core/auth.py`, `app/auth/routes.py`)

On a brand-new database (`user_count == 0 and not sys_cfg.setup_completed`), `request_context_and_auth_middleware` redirects all non-setup requests to `/setup`. Submitting `/setup` creates either:
1. **Single-User Local Mode** (`allow_separate_accounts = False`): Creates `local@nvlearn.local` with `is_admin=True` and a random password hash. On every future request, `load_request_user()` automatically logs in this user and populates `request.session["user_id"]`, redirecting `/login` and `/register` straight to `/`.
2. **Multi-User Mode** (`allow_separate_accounts = True`): Creates an admin user and optionally enables 6-digit Gmail OTP verification (`require_email_confirmation`).

```python
# app/core/auth.py
def load_request_user(request: Request, db: Session) -> User | AnonymousUser:
    """Resolve current user for the request (handling Single-User Local Mode auto-login)."""
    config = SystemConfig.get_config(db)

    if not config.allow_separate_accounts:
        user_count = db.scalar(select(func.count(User.id))) or 0
        if user_count > 0:
            local_user = (
                db.scalars(select(User).where(User.email == "local@nvlearn.local")).first()
                or db.scalars(select(User).order_by(User.id.asc())).first()
            )
            if local_user is not None:
                if "session" in request.scope and request.session.get("user_id") != local_user.id:
                    request.session["user_id"] = local_user.id
                return local_user

    if "session" in request.scope:
        raw_id = request.session.get("user_id")
        if raw_id is not None:
            try:
                user = db.get(User, int(raw_id))
                if user is not None:
                    return user
            except (TypeError, ValueError):
                pass
            request.session.pop("user_id", None)

    return AnonymousUser()
```

Protected routes inject `current_user: User = Depends(require_user)` (or `Depends(require_admin)`). Unlike Flask-Login's `@login_required` which always redirected to `/login`, `require_user` inspects `is_api_request(request)` so browser navigation gets a `302` redirect while `fetch()` / JSON / `/api/*` calls receive an HTTP `401` JSON response. Notice also that `get_current_user` checks `object_session(state_user) is not db` and reloads `User` into the route's `db` session whenever `get_db` is overridden (such as in pytest), ensuring mutations + `db.commit()` always persist on the active session.

### Gmail OTP Flow & Password Hashing (`app/core/security.py`, `email_service.py`)

When `require_email_confirmation` is active in multi-user mode, `/register` and `/login` store pending state (`pending_register` or `pending_login`, `pending_auth_code`, `pending_auth_expires_at` with 10-minute TTL) inside the signed Starlette session cookie and dispatch the 6-digit code in a daemon thread via `email_service.send_email_threaded()` (resolving Gmail SMTP credentials from `SystemConfig` with `.env` `EMAIL` / `APP_PASSWORD` fallback).

To eliminate the `Werkzeug` dependency while keeping every existing password hash in `instance/notes.db` valid, `app/core/security.py` implements Werkzeug-compatible `pbkdf2:sha256` and `scrypt` hashing/verification using Python's standard-library `hashlib.pbkdf2_hmac`, `hashlib.scrypt`, and constant-time `hmac.compare_digest`.

### Credential Encryption at Rest (`app/settings/crypto.py`)

User AI API keys and SMTP App Passwords are encrypted at rest with symmetric **Fernet** encryption derived deterministically from `SECRET_KEY`:

```python
# app/settings/crypto.py
def _get_fernet() -> Fernet:
    """Derive a deterministic Fernet instance from the active SECRET_KEY."""
    cfg = app_config_var.get() or Config
    secret_key = getattr(cfg, "SECRET_KEY", None) or "dev-fallback-secret-key"
    digest = hashlib.sha256(str(secret_key).encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)
```

---

## 5. Unified Flash Messaging & Jinja2 Template Bridge

### Dual-Mode Flash Architecture (`app/core/flash.py` + `static/js/script.js`)

In Flask, `flash()` worked naturally across `302`/`303` redirects because the redirected `GET` request rendered `get_flashed_messages()`. However, modern `fetch()` calls that return JSON without reloading the page would leave flashed messages stuck in the session until the next navigation.

NVLearn solves this with a dual-mode pipeline:
1. `flash(request, message, category)` appends `[category, message]` into `request.session["_flashes"]`.
2. On HTML redirects, the next rendered page calls `get_flashed_messages(with_categories=true)` inside `templates/base.html` or `templates/take-quiz.html`, popping `_flashes` and invoking client-side `flash(msg, category)`.
3. On `fetch()` / JSON responses (`X-Requested-With: fetch` or `Accept: application/json`), `flash_header_middleware` pops `_flashes` and attaches them as a JSON array in the `X-Flash-Messages` response header.
4. On the client, `static/js/script.js` wraps `window.fetch` so every same-origin request automatically sends `X-Requested-With: fetch` and renders any `X-Flash-Messages` header as floating alert toasts without reloading the page:

```javascript
// static/js/script.js
(function installFetchFlashInterceptor() {
    if (typeof window === 'undefined' || typeof window.fetch !== 'function') return;
    const origFetch = window.fetch.bind(window);
    window.fetch = async function wrappedFetch(input, init) {
        const opts = init ? Object.assign({}, init) : {};
        const reqUrl = typeof input === 'string' ? input : (input && input.url) || '';
        const isSameOrigin =
            reqUrl.startsWith('/') ||
            reqUrl.startsWith(window.location.origin);

        if (isSameOrigin) {
            const headers = new Headers(opts.headers || (input instanceof Request ? input.headers : undefined));
            if (!headers.has('X-Requested-With')) {
                headers.set('X-Requested-With', 'fetch');
            }
            opts.headers = headers;
        }

        const response = await origFetch(input, opts);
        try {
            const rawFlashes = response.headers && response.headers.get('X-Flash-Messages');
            if (rawFlashes) {
                const items = JSON.parse(rawFlashes);
                if (Array.isArray(items)) {
                    items.forEach((pair) => {
                        if (Array.isArray(pair) && pair.length >= 2) {
                            flash(pair[1], pair[0]);
                        }
                    });
                }
            }
        } catch (err) {
            // Ignore malformed flash header cleanly
        }
        return response;
    };
})();
```

### Jinja2 Template Bridge & CSRF (`app/core/templates.py`, `app/core/csrf.py`)

Starlette's `Jinja2Templates` differs from Flask's `render_template()` in three ways: it has no blueprint-dotted endpoint names (`"notes.edit_note"`), it expects `path=` rather than `filename=` for static files, and it returns full URLs from `request.url_for()` instead of paths. `app/core/templates.py` bridges all three via `@pass_context` globals (`url_for`, `get_flashed_messages`, `csrf_token`):
- **`ENDPOINT_MAP`**: Maps Flask names (e.g., `"notes.edit_note"` → `"edit_note"`, `"settings.settings"` / `"settings.index"` → `"settings_index"`).
- **`_iter_routes()`**: Recursively walks FastAPI 0.168's nested `_IncludedRouter` nodes to separate route path parameters from extra query parameters before calling `request.app.url_path_for(...)`.
- **`build_template_context()`**: Injects `current_user` (or `AnonymousUser()`), `system_config`, `drawio_base_url` / `drawio_is_local`, `ai_request_timeout`, and `current_endpoint` on every render.
- **CSRF Protection**: HTML forms (`setup.html`, `login.html`, `register.html`, `add_note.html`, `edit_note.html`) include `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">`, validated on submission via `require_csrf(request, csrf_token)` using `secrets.compare_digest`.

---

## 6. Notes Lifecycle, Tag Filtering, Sorting & Instant `BackgroundTasks`

### CRUD, Bin, Tags & Hybrid Search (`app/notes/routes.py`, `vector_store.py`)

- **Listing & Tag Extraction (`GET /notes`)**: Fetches active (`in_bin != True`) notes for `current_user`. When more than one note exists, it aggregates tag frequencies, promoting tags that appear more than twice or match `Config.DEFAULT_TAGS` into `main_tags` (capped at 8) and placing remaining tags in `extra_tags`. Client-side JavaScript handles sorting (`Title A–Z`, `Z–A`, `Recently Opened`, `Least recently opened`) and tag filtering without extra roundtrips.
- **Soft-Delete Bin**: `POST /move_to_bin/{note_id}` sets `in_bin = True` and removes the note from ChromaDB (`delete_note_vector`); `POST /restore/{note_id}` sets `in_bin = False` and re-indexes (`upsert_note_vector`); `POST /delete/{note_id}` cascades deletion to owned `Diagram` rows and removes the vector entry.
- **Hybrid Search (`/search/{query}`, `/search-results/{query}`)**: `get_keyword_and_vector_matched_notes()` combines SQL `Note.title.contains(query)` matches with ChromaDB semantic matches (`DEFAULT_DISTANCE_THRESHOLD = 0.9` cosine distance in per-user `user_<user_id>_notes` collections), deduplicating by note ID.

### Why `BackgroundTasks` Uses Its Own `SessionLocal()` (`app/jobs.py`)

In Flask, creating or editing a note ran `get_meta_data()` (an AI network call) and `upsert_note_vector()` (a ChromaDB embedding call) synchronously *before* returning the redirect, making form saves feel sluggish. In FastAPI, `/add_note`, `/edit/{note_id}`, `/upload_note_file`, and `/save_mermaid_notes` commit the SQLite row immediately, associate draft diagrams, return `RedirectResponse(..., status_code=303)` or `JSONResponse` right away, and schedule `run_post_save_note_tasks` via `BackgroundTasks`:

```python
# app/notes/routes.py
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
```

Crucially, `run_post_save_note_tasks` opens **its own** `SessionLocal()` session rather than receiving the route's `db` session:

```python
# app/jobs.py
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
    finally:
        current_user_var.reset(user_token)
        current_db_var.reset(db_token)
        db.close()
```

Because `request_context_and_auth_middleware` closes the request's `db` session in its `finally:` block as soon as the HTTP response is sent, reusing `request.state.db` inside a `BackgroundTasks` worker would fail on a closed session. Passing integer IDs (`note.id`, `current_user.id`) and opening a fresh `SessionLocal()` avoids detached-session errors and keeps SQLite transactions short.

---

## 7. Section-Wise Document & Camera OCR Pipeline

### Non-Blocking Offloading via `asyncio.to_thread()` (`app/uploads/routes.py`)

Because `upload_note_file` is an `async def` endpoint running on Uvicorn's single-threaded event loop, calling CPU-bound `pymupdf` / `Pillow` / `pytesseract` code or blocking `requests` / `genai` HTTP calls directly inside the coroutine would freeze every other concurrent request. Instead, `upload_note_file` reads the `UploadFile` bytes asynchronously and offloads extraction + AI formatting onto a worker thread via `await asyncio.to_thread(...)`:

```python
# app/uploads/routes.py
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
```

### Digital PDF, DOCX, and Camera Vision Extraction (`app/services/extraction_service.py`)

`extraction_service.py` outputs an ordered `list[Region]` (`kind="text" | "diagram"`) in human reading order:
1. **Digital PDFs (`extract_pdf_regions`)**: Parses `page.get_text("dict")`, skipping running headers/footers in the top/bottom 5% of page height. If a page has `< 30` non-whitespace characters or `> 15%` `\ufffd` replacement characters, it is rendered at 200 DPI and routed to the scanned/vision pipeline. Otherwise, text blocks, raster images, and clustered vector drawings (`> 60×60 pt`) are sorted via `_sort_regions_reading_order()`, which detects full-width spanning bands (`> 60%` of page width) and splits two-column layouts along vertical whitespace gutters (`_find_gutter_split`).
2. **DOCX Files (`extract_docx_regions`)**: Walks `word/document.xml` sequentially, mapping `r:embed` / `v:id` image relationships from `word/_rels/document.xml.rels`, skipping duplicate `<mc:Fallback>` blocks, and converting `<w:tbl>` elements into Markdown pipe tables while splitting inline images right where they appear in paragraphs.
3. **Camera Photos & Scanned Pages (`extract_images_regions`)**: Applies EXIF orientation transpose, downscales images to `<= 2000px` JPEG when needed, and packs images into batches up to **19 MB base64** (`MAX_BATCH_BASE64_BYTES`). Each batch calls Gemini Vision (`action="detect_regions"`) to return `box_2d` `[ymin, xmin, ymax, xmax]` coordinates (`0–1000`), runs Non-Maximum Suppression (`_apply_nms`, `iou_threshold=0.6`), crops diagram regions with 15px padding via `Pillow`, and recursively splits failing batches in half down to a whole-image `pytesseract` fallback.

### Anchor-Safe Formatting (`app/services/note_service.py`)

Before calling `ask_gemini(action="format_note", ...)`, `_build_and_save_regions_note` stores each cropped diagram in SQLite and inserts `![Diagram](/diagram_image/<id>.png)`. `format_note_content()` converts those links to `%%__DIAGRAM_N__%%` placeholders, skips formatting if the note has no diagrams and `< 800` chars (or exceeds `MAX_FORMAT_CHARS = 40_000`), and validates the AI output:
- Any dropped `%%__DIAGRAM_N__%%` placeholder is re-appended safely.
- Any invented placeholder ID is stripped by `_placeholders_to_md()`.
- If word count drifts by more than `WORD_DRIFT_TOLERANCE = 0.05` (5%) on notes over 50 words, the original extracted Markdown is returned unchanged.

---

## 8. Role-Based BYOK AI Engine & Multi-Action Chat Orchestrator

### Strict Role Separation & Provider Support (`ai_service.py`)

NVLearn has zero server-side default API keys and performs **no** cross-provider fallback. Every AI call specifies `role="router"` (intent classification in `ask_intent_router`) or `role="note"` (note creation/editing, chat replies, summaries, flashcards, quizzes, metadata, OCR):
- **Google Gemini**: Supports pinned model IDs or `"auto"` quota-rolling mode.
- **Cloudflare Workers AI**: Calls `/accounts/<id>/ai/run/<model>` with `response_format` JSON schema on the router.
- **OpenAI-Compatible Endpoints**: Calls `<base_url>/chat/completions` (Ollama, LM Studio, OpenRouter, Groq, vLLM) with optional API keys and automatic fallback when a local server rejects `response_format` with HTTP `400`/`422`.

### Dynamic Model Discovery & Per-Key Rate-Limit Blacklisting

In `"auto"` mode, `_discover_gemini_models()` calls `client.models.list()`, filters out non-text models (`_EXCLUDED_MODEL_TAGS`: `tts`, `image`, `live`, `embedding`, etc.), and caches results per 16-char SHA-256 key fingerprint for 6 hours (`21600s`) under `_DISCOVERY_LOCK`. `_get_ordered_gemini_models()` sorts models by `(tier_rank, -version, is_preview, model_id)`—preferring `lite` models for routing/summaries and `flash`/tier models for heavy study tasks—and skips any `(key_fp, model_id)` currently blacklisted in `_MODEL_COOLDOWNS`:

```python
# ai_service.py
def _record_gemini_rate_limit(key_fp: str, model_id: str, err: Exception) -> None:
    """Record a per-key rate-limit cooldown for a Gemini model (daily/zero vs per-minute)."""
    if not key_fp:
        return
    err_str = str(err).lower()
    if (
        "perday" in err_str
        or "requestsperday" in err_str
        or "limit: 0" in err_str
        or "limit:0" in err_str
    ):
        cooldown_seconds = _seconds_until_midnight_pt()
        reason = "daily/zero-quota"
    else:
        cooldown_seconds = 65.0
        reason = "per-minute"

    with _DISCOVERY_LOCK:
        _MODEL_COOLDOWNS[(key_fp, model_id)] = time.time() + cooldown_seconds
```

### Multi-Action Chat Orchestrator (`app/ai/routes.py`, `app/chat/routes.py`)

1. **History Loading & Context Trimming**: When `session_id` is supplied, `/ai-response` loads up to the last 50 `ChatMessage` rows and trims older messages via `trim_messages_to_budget()` against `get_history_token_budget(current_user)` (which reserves 30% headroom, clamped between `768` and `2048` tokens, from the user's `ai_context_window`).
2. **Routing & Execution**: `await asyncio.to_thread(build_ai_instructions, ...)` returns a list of actions (`chat`, `rename_chat`, `create_note`, `get_note`, `note_action`, `edit_note`, `create_flashcards`, `create_quiz`, `error`). Each blocking vector lookup, batch summary (`chunk_notes_content` + `summarize_notes_in_batches`), or AI call runs inside `await asyncio.to_thread(...)`.
3. **Multimodal & Mermaid**: Note actions attach existing diagram images via `prepare_note_and_diagrams()`; AI-created or edited notes containing `[[MERMAID_START]]...[[MERMAID_END]]` set `mermaid_needs_conversion = True` and return `mermaid_notes` to the client while `BackgroundTasks` refreshes ChromaDB vectors.
4. **Rate-Limit Cooldown & Persistence**: Any `rate_limit` response sets `request.session["note_action_cooldown_until"]` for 5 minutes (forcing `chat_only=True` temporarily), and both the user prompt and assistant response are persisted to `ChatSession` / `ChatMessage` before returning JSON.

---

## 9. Rich-Text Editor, Math Protection & Self-Hosted Draw.io

### Math-Protected Markdown & TipTap v3 (`utils.py`, `static/js/script.js`, `templates/base.html`)

Markdown parsers like Python's `markdown` and JS `marked.js` interpret underscores (`x_1 + x_2`) and backslashes inside LaTeX as `<em>` tags or escapes. Both the server (`md_to_html` in `utils.py`) and the client (`renderMarkdown` in `static/js/script.js`) protect math blocks with placeholders before parsing Markdown and restore them afterward:

```javascript
// static/js/script.js
    const mathBlocks = [];
    const protectedText = rawText.replace(
        /(```[\s\S]*?```|`[^`\n]+`|\[\[MERMAID_START\]\][\s\S]*?\[\[MERMAID_END\]\]|\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\s)(?:\\.|[^$\n\\])+?(?<!\s)\$)/g,
        (match) => {
            if (match.startsWith('`')) return match;
            const idx = mathBlocks.length;
            mathBlocks.push(match);
            return `MATHPLACEHOLDER${idx}END`;
        }
    );
```

Inside `add_note.html` and `edit_note.html`, `static/js/tiptap-bundle.js` mounts TipTap v3 on `#markdownEditor` with `@tiptap/extension-mathematics` (KaTeX) and an interactive Equation Modal. On form submit, `editor.getMarkdown()` and `editor.getHTML()` are written into the form alongside `draft_diagram_ids`.

### Draw.io `ui=kennedy`, `xmlpng` Rollback & Vector Eraser (`app/diagrams/routes.py`, `nvlearn-eraser.js`)

- **Local-First Hosting**: `build_template_context()` checks whether `static/vendor/drawio/index.html` exists (installed via `scripts/install_drawio.py`), setting `NVLEARN_DRAWIO_BASE_URL` to the local bundle (`&offline=1`) or falling back to `https://embed.diagrams.net/`.
- **Custom Vector Eraser (`static/js/nvlearn-eraser.js`)**: Injected via Draw.io's `PostConfig.js`, this plugin inserts a native `.geButton` (`Eraser (E)`) beside Freehand in `.geToolbar`, adapts its icon/cursor/highlight colors dynamically on dark/light toggle, and removes scrubbed strokes in one undoable `graph.getModel().beginUpdate()` transaction.
- **Snapshot & Rollback Safety**: Saving an already-attached diagram via `POST /save_diagram` copies its prior `diagram_data` into `original_diagram_data` and stamps `dirty_since`. If the user leaves `/edit/{note_id}` without submitting, a `pagehide` `navigator.sendBeacon('/restore_diagrams', ...)` call (backed up by the 30-minute `rollback_stale_diagrams` scheduler job) restores the original diagram cleanly.
- **Background Mermaid Conversion**: `window.convertPendingMermaidNotes` feeds `[[MERMAID_START]]` blocks into a hidden Draw.io `<iframe>`, exports `xmlpng`, saves via `/save_diagram`, and updates the note via `POST /save_mermaid_notes`.

---

## 10. Practice Hub, Spaced-Review Ratios & Analytics

- **Flashcard Sets (`app/practice/routes.py`, `static/js/script.js`)**: AI-generated flashcards start with `is_saved = False` (eligible for cleanup every 10 minutes by `delete_flashcards`). In `view-flashcards.html`, clicking a 3D card flips it and reveals **Needs Review** / **Got It** buttons. `POST /save-flashcards/{id}` sets `is_saved = True` and persists `incorrect_ratio = incorrect_attempts / flashcard_count`. The home dashboard (`GET /`) queries the top 5 saved sets with `incorrect_ratio > 0.0` ordered descending so weak topics surface first.
- **Quizzes & Tag Analytics**: `POST /save-quiz/{id}` marks the quiz saved (`is_saved = True`, exempting it from the 3-hour `delete_expired_quizzes` job) and appends a `QuizAttempt` row (`correct_answers`, `incorrect_answers`, `unanswered`). `GET /practice-hub` aggregates both all-time and most-recent-5 averages overall and per major tag, passing `graph_data` and `recent_attempts_graph_data` to vendored **ApexCharts**.

---

## 11. Settings & Global Break Reminder Engine

### Settings Endpoints (`app/settings/routes.py`)

Mounted under `prefix="/settings"`, `app/settings/routes.py` serves `/settings/` and JSON endpoints for:
- **Profile & Security**: `update_username`, `request_email_change` / `verify_email_change` / `cancel_email_change` (with 10-minute 6-digit OTP when enabled), and `change_password`.
- **AI Roles & Preferences**: `fetch_role_models`, `save_ai_role`, `test_ai_role` (offloaded via `asyncio.to_thread`), `remove_ai_role`, and `save_ai_preferences` (`auto_metadata_enabled`, `custom_ai_instructions`, `default_practice_count`, `ai_request_timeout` `15–600s`, `ai_context_window` `2048–131072`).
- **Admin Instance Mode**: `update_instance_auth` allows switching between Single-User Local Mode and Multi-User Mode (requiring an admin email/password first when transitioning from `local@nvlearn.local`).
- **Break Preferences**: `POST /settings/save-break-preferences` validates `5 <= interval <= 180` and `1 <= duration <= 30` (rejecting booleans), persists user preferences, and returns `{"ok": True, "breaks": ...}`.

### Global Break Timer Engine (`templates/base.html`, `static/js/script.js`)

On all authenticated non-auth/setup pages, `base.html` renders `#nvlearn-break-overlay` (`z-index: 99999`) and injects `window.NVLEARN_BREAK_CONFIG`. `initBreakReminderSystem()` in `static/js/script.js` coordinates breaks across pages and tabs:
- **Cross-Tab Sync**: State (`{ mode, remainingStudyMs, breakEndsAt, promptIndex, configSig, lastTickAt }`) is stored in `localStorage` under `nvlearn_break_state_<userId>` and synchronized live via `window.addEventListener('storage', ...)`. Using a shared `lastTickAt` delta prevents multiple open tabs from double-counting study time.
- **Idle / Away Handling (`visibilitychange`)**: Study time pauses while `document.hidden` is true; if the user stays away for `>= durationMinutes`, `remainingStudyMs` resets to a full study interval upon returning.
- **Non-Destructive Freeze & Accessibility**: Showing the overlay blurs the background without unmounting open TipTap editors, Draw.io frames, or quizzes, traps `Tab` focus inside the dialog, blocks `Escape`, cycles through 20 non-repeating stretch/eye-rest prompts (`pickNextPromptIndex`), handles both left-click and middle-click (`auxclick` `button === 1`) on the footer `Settings → Breaks` link, and plays synthesized sine-wave chimes via the Web Audio API (`playBreakChime`).

---

## 12. CSS Styling Summary (`static/css/styles.css`)

NVLearn uses a single vanilla stylesheet (`static/css/styles.css`) driven by `:root` CSS custom properties (`--bg-main`, `--bg-card`, `--bg-subtle`, `--bg-nav`, `--text-main`, `--text-muted`, `--accent-text`, `--accent-soft`, `--border-color`, and semantic status colors) paired with `html.dark` overrides for instant Light, Dark, and System theme switching without page reloads.

The layout uses a fixed top navigation bar (`z-index: 1000`), a collapsible left sidebar (`170px` sliding via `transform: translateX(-170px)`), and centered responsive containers for cards, settings panels, TipTap editing (`1040px` max width), and full-screen modals—including the backdrop-blurred `#nvlearn-break-overlay` (`z-index: 99999`) and consistent `.markdown-body` typography for tables, blockquotes, and fenced code blocks.

---

## 13. Testing Strategy in FastAPI (`tests/conftest.py` & `tests/`)

In Flask, `tests/conftest.py` booted `create_app(TestConfig)`, entered `with app.app_context():`, and relied on `app.test_client()` and `client.session_transaction()`. In FastAPI, `tests/conftest.py` builds an isolated `FastAPI` app backed by an in-memory `StaticPool` SQLite database (`sqlite:///:memory:`), overrides `get_db`, and provides `TestClient(app, follow_redirects=False)` alongside signed Starlette cookie helpers:

```python
# tests/conftest.py
@pytest.fixture
def db(app):
    """Yield an SQLAlchemy Session bound to the test app and override get_db."""
    session = app.state.session_factory()

    def _override_get_db():
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()


@pytest.fixture
def client(app, db):
    """Return an unauthenticated FastAPI TestClient (redirects not followed automatically)."""
    with TestClient(app, follow_redirects=False) as c:
        yield c


@pytest.fixture
def logged_in_client(app, db, user):
    """Return a FastAPI TestClient with the primary user's session pre-authenticated."""
    with TestClient(app, follow_redirects=False) as c:
        set_client_session(c, {"user_id": user.id})
        yield c
```

`set_client_session()` signs `{"user_id": user.id}` with `itsdangerous.TimestampSigner` under `domain="testserver.local"` so `SessionMiddleware` authenticates requests identically to a real browser cookie, and `get_client_session()` decodes the cookie jar directly to inspect `pending_register`, `pending_login`, and `note_action_cooldown_until` state across the 156 tests in `tests/`.
