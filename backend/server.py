import asyncio
import errno
import json
import os
import re
import socket
import sqlite3
import sys
import threading
from contextlib import asynccontextmanager, suppress
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from . import analysis
from .analysis import Strict
from .library import (
    LIMIT,
    SELECT,
    Library,
    Problem,
    add_term,
    atomic,
    check,
    edit_term,
    image_tag_ids,
    move_file,
    normalize,
    one,
    relative,
    set_tags,
    tags,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEFAULT_CONFIG = ROOT / "backend/.env.example"
FRONTEND_DIST = ROOT / "frontend/dist"
INSTANCE = sha256(os.fsencode(ROOT)).hexdigest()
STARTUP_GRACE = 15
CLOSE_GRACE = 10
lock = threading.RLock()
wake = threading.Event()
stop = threading.Event()
busy = False
lib = None
issue = ""
warning = ""

storage_errors = (OSError, sqlite3.Error, Problem, ValueError, KeyError)
analysis_errors = (
    *storage_errors,
    httpx.HTTPError,
    TypeError,
    AttributeError,
    IndexError,
    StopIteration,
    RuntimeError,
)


def read(path):
    return {
        k: json.loads(v)
        for k, v in (
            line.split("=", 1)
            for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        )
    }


def load_config():
    defaults = read(DEFAULT_CONFIG)
    local = DATA / ".env"
    try:
        check(not DATA.is_symlink() and not local.is_symlink(), "Unsafe config path.")
        if local.exists():
            check(local.is_file(), "Expected a settings file.")
            DATA.chmod(0o700)
            local.chmod(0o600)
            defaults.update({k: v for k, v in read(local).items() if k in defaults})
        configured_port = defaults["PORT"]
        check(
            type(configured_port) is int and 1024 <= configured_port <= 65535,
            "Invalid port.",
        )
    except storage_errors:
        raise SystemExit(
            "Cannot read data/.env. Use the format in backend/.env.example and a port between 1024 and 65535."
        ) from None
    return defaults


cfg = read(DEFAULT_CONFIG)
port = cfg["PORT"]


class BrowserSessions:
    """Track pages and HTTP requests for a Dock-launched server."""

    def __init__(self):
        self.pages = 0
        self.requests = 0
        self.idle_until = monotonic() + STARTUP_GRACE
        self.quit_at: float | None = None
        self.closing = asyncio.Event()

    def request_quit(self):
        if self.quit_at is None:
            self.quit_at = monotonic() + CLOSE_GRACE
            stop.set()
            wake.set()

    def can_start_analysis(self):
        return bool(self.pages) and self.quit_at is None and not stop.is_set()

    async def events(self):
        self.pages += 1
        wake.set()
        try:
            # A streaming response observes the browser disconnect even if
            # pagehide never ran, for example when the browser was force quit.
            while not self.closing.is_set():
                yield ": connected\n\n"
                try:
                    await asyncio.wait_for(self.closing.wait(), timeout=15)
                except TimeoutError:
                    pass
        finally:
            self.pages -= 1
            if not self.pages:
                self.idle_until = monotonic() + CLOSE_GRACE

    async def wait_until_idle(self):
        while True:
            await asyncio.sleep(0.25)
            # The worker and mutating handlers can hold this lock. Try again
            # on the next tick instead of blocking the web server.
            if not lock.acquire(blocking=False):
                continue
            try:
                if self.quit_at is None and self.pages:
                    continue
                deadline = self.idle_until if self.quit_at is None else self.quit_at
                if not (self.requests or busy) and monotonic() >= deadline:
                    stop.set()
                    self.closing.set()
                    return
            finally:
                lock.release()


browser_sessions: BrowserSessions | None = None


def persist(**changes):
    check(not DATA.is_symlink(), "Unsafe data folder.")
    new = cfg | changes
    DATA.mkdir(exist_ok=True, mode=0o700)
    DATA.chmod(0o700)
    atomic(
        DATA / ".env",
        "".join(f"{k}={json.dumps(v, ensure_ascii=False)}\n" for k, v in new.items()),
    )
    cfg.update(changes)


def enabled():
    return cfg["ENABLED"] and bool(cfg[cfg["ACTIVE_PROVIDER"] + "_API_KEY"])


def current():
    check(lib, "Open or reconnect your library.")
    return lib


def save_analysis_tags(db, key, names, vocabulary):
    known_ids = {tag["normalized"]: tag["tag_id"] for tag in vocabulary}
    ids = image_tag_ids(db, key)
    ids.extend(
        known_ids.get(normalize(name)) or add_term(db, name)
        for name in names
    )
    set_tags(db, key, ids)


def process():
    global busy
    with lock:
        if not lib or not enabled() or busy:
            return False
        if browser_sessions is not None and not browser_sessions.can_start_analysis():
            return False
        library = lib
        settings = cfg.copy()
        with library.transaction() as (db, _):
            row = db.execute(
                SELECT
                + " WHERE analysis_status='pending' AND trash.image_id IS NULL ORDER BY imported_at LIMIT 1"
            ).fetchone()
            if not row:
                return False
            key = row["image_id"]
            db.execute(
                "UPDATE images SET analysis_status='processing' WHERE image_id=?",
                (key,),
            )
        busy = True
    try:
        try:
            with lock:
                with library.connect() as db:
                    latest = one(db, SELECT + " WHERE image_id=?", key)
                    category = one(
                        db, "SELECT name FROM categories WHERE id=?", latest["category_id"]
                    )["name"]
                    vocabulary = tags(db)
                if latest["trashed"] or not enabled() or (
                    browser_sessions is not None
                    and not browser_sessions.can_start_analysis()
                ):
                    with library.transaction() as (db, _):
                        db.execute(
                            "UPDATE images SET analysis_status='pending' WHERE image_id=?",
                            (key,),
                        )
                    return False
                data = library.path(relative(latest)).read_bytes()
            result = analysis.request(
                settings,
                data=data,
                category=category,
                vocab=[tag["term"] for tag in vocabulary],
            )
            with lock, library.transaction() as (db, _):
                save_analysis_tags(db, key, result.tags, vocabulary)
                db.execute(
                    "UPDATE images SET analysis_status='completed',analysis_text=?,analysis_error=NULL WHERE image_id=?",
                    (
                        result.analysis,
                        key,
                    ),
                )
        except analysis_errors:
            with lock, library.transaction() as (db, _):
                db.execute(
                    "UPDATE images SET analysis_status='failed',analysis_error='Check connection, model, credit or response format.' WHERE image_id=?",
                    (key,),
                )
    finally:
        with lock:
            busy = False
    return True


def worker():
    global warning
    while not stop.is_set():
        wake.wait()
        wake.clear()
        try:
            while not stop.is_set() and process():
                with lock:
                    warning = ""
        except storage_errors:
            with lock:
                warning = "Analysis paused. Check library access and reopen the library."


@asynccontextmanager
async def lifespan(app):
    global lib, issue, warning
    lib, issue, warning = None, "", ""
    try:
        path = library_path()
        check(not path.is_symlink(), "Use a real folder for data/library.")
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            lib = Library(path)
    except Problem as e:
        issue = str(e)
    except storage_errors:
        issue = "Library unavailable. Check data/library and its permissions."
    stop.clear()
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    wake.set()
    if browser_sessions is not None:
        browser_sessions.idle_until = monotonic() + STARTUP_GRACE
    try:
        yield
    finally:
        stop.set()
        wake.set()
        thread.join(2)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def error(msg, status=400):
    return JSONResponse({"detail": msg}, status_code=status)


@app.middleware("http")
async def protect(request: Request, call_next):
    h = request.headers
    host = f"127.0.0.1:{port}"
    if (
        h.get("host") != host
        or h.get("origin", "http://" + host) != "http://" + host
        or h.get("sec-fetch-site") == "cross-site"
    ):
        return error("Local access only.", 403)
    if request.method != "GET" and (h.get("x-atlas") != "1" or not h.get("origin")):
        return error("Invalid origin.", 403)
    session = browser_sessions
    if session is not None and (
        session.closing.is_set()
        or (request.method != "GET" and session.quit_at is not None)
    ):
        return error("Design Atlas is quitting.", 503)
    if request.url.path == "/api/import" and (
        not h.get("content-length", "").isdigit()
        or int(h["content-length"]) > LIMIT * 10 + 1048576
    ):
        return error("Batch too large. Limit 320 MB.", 413)
    tracked = session is not None and request.url.path != "/api/session"
    if tracked:
        session.requests += 1
    try:
        r = await call_next(request)
    except Exception:  # noqa: BLE001 - keep internal errors and credentials out of HTTP responses
        return error("Operation failed. Check library access and file conflicts.", 409)
    finally:
        if tracked:
            session.requests -= 1
    r.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    return r


@app.exception_handler(Problem)
async def problem(request, e):
    return error(str(e))


@app.exception_handler(RequestValidationError)
async def invalid(request, e):
    return error("Check the supplied values.")


@app.get("/health")
async def health():
    return {
        "ok": True,
        "service": "design-atlas",
        "instance": INSTANCE,
        "pid": os.getpid(),
    }


@app.get("/api/session")
async def page_session():
    if browser_sessions is None:
        return Response(status_code=204)
    return StreamingResponse(browser_sessions.events(), media_type="text/event-stream")


@app.get("/api/state")
def state(tag: str | None = None):
    with lock:
        result = {
            "path": str(DATA / "library"),
            "active": cfg["ACTIVE_PROVIDER"],
            "enabled": cfg["ENABLED"],
            "ready": enabled(),
            "warning": warning,
            "issue": issue,
            "opened": False,
            "providers": {
                p: {
                    "model": cfg[p + "_MODEL"],
                    "suffix": ("••••" + cfg[p + "_API_KEY"][-4:])
                    if cfg[p + "_API_KEY"]
                    else "",
                }
                for p in ("OPENAI", "ANTHROPIC")
            },
        }
        if lib:
            try:
                result.update(lib.snapshot(tag), opened=True)
            except storage_errors:
                result.update(
                    issue="Library unavailable. Check data/library and reopen."
                )
        return result


class Open(Strict):
    create: bool = False


def library_path():
    check(not DATA.is_symlink(), "Use a real data folder inside the project.")
    return DATA / "library"


@app.post("/api/open")
def choose(req: Open):
    global lib, issue, warning
    with lock:
        check(not busy, "Wait for current analysis to finish.")
        path = library_path()
        if req.create:
            DATA.mkdir(exist_ok=True, mode=0o700)
        candidate = Library(path, req.create)
        lib, issue, warning = candidate, "", ""
        wake.set()


MODEL_ID = r"^[a-zA-Z0-9_-][a-zA-Z0-9._:-]{0,239}$"


class ProviderKey(Strict):
    provider: Literal["OPENAI", "ANTHROPIC"]
    key: str = Field(default="", max_length=512)


class ModelRequest(ProviderKey):
    model: str = Field(pattern=MODEL_ID)


class Settings(ModelRequest):
    delete: bool = False
    enabled: bool


def validate_provider_key(key):
    check(not key or re.fullmatch("[!-~]{8,512}", key), "Enter a valid key.")


def request_key(req):
    validate_provider_key(req.key)
    with lock:
        key = req.key or cfg[req.provider + "_API_KEY"]
    check(key, "Enter an API key for this provider.")
    return key


@app.post("/api/models")
def provider_models(req: ProviderKey):
    key = request_key(req)
    try:
        return {"models": analysis.list_models(req.provider, key)}
    except analysis_errors:
        raise Problem(
            "Model list unavailable. Check the API key and connection."
        ) from None


@app.post("/api/models/estimate")
def estimate_model(req: ModelRequest):
    key = request_key(req)
    try:
        return {"input_tokens": analysis.count_sample(req.provider, key, req.model)}
    except analysis_errors:
        raise Problem(
            "Sample token count unavailable for this model or API key."
        ) from None


@app.post("/api/settings")
def settings(s: Settings):
    with lock:
        validate_provider_key(s.key)
        p = s.provider
        persist(
            ACTIVE_PROVIDER=p,
            ENABLED=s.enabled,
            **{
                p + "_MODEL": s.model,
                p + "_API_KEY": "" if s.delete else s.key or cfg[p + "_API_KEY"],
            },
        )
        wake.set()


class AnalysisStatus(Strict):
    enabled: bool


@app.post("/api/analysis-status")
def set_analysis_status(req: AnalysisStatus):
    with lock:
        check(
            not req.enabled or cfg[cfg["ACTIVE_PROVIDER"] + "_API_KEY"],
            "Save an API key before resuming analysis.",
        )
        persist(ENABLED=req.enabled)
        wake.set()


@app.post("/api/test")
def test_connection():
    with lock:
        settings = cfg.copy()
    try:
        analysis.request(settings, test=True)
    except analysis_errors:
        raise Problem(
            "Connection failed. Check saved key, model and network."
        ) from None


@app.get("/api/export")
def export():
    with lock:
        return JSONResponse(
            current().snapshot(),
            headers={"Content-Disposition": 'attachment; filename="design-atlas.json"'},
        )


@app.get("/api/image/{key}")
def image(key: str):
    with lock, current().connect() as db:
        row = one(db, SELECT + " WHERE image_id=?", key)
        return Response(
            current().path(relative(row)).read_bytes(),
            media_type="image/"
            + ("jpeg" if row["file_ext"] == "jpg" else row["file_ext"]),
        )


@app.post("/api/import")
def upload(
    files: list[UploadFile],
    category: int = Form(),
    source: str = Form(""),
    atomic_batch: bool = Form(False),
):
    if source:
        u = urlsplit(source)
        check(
            u.scheme in ("http", "https")
            and u.hostname
            and not u.username
            and len(source) <= 2048
            and not re.search(r'[\s<>"\\]', source),
            "Use a valid HTTP or HTTPS source URL.",
        )
    results = []
    with lock:
        library = current()

        def save_one(db, undo, file):
            return library.save(
                db,
                undo,
                file.file.read(LIMIT + 1),
                category,
                source,
            )

        if atomic_batch:
            with library.transaction() as (db, undo):
                for i, file in enumerate(files):
                    try:
                        results.append({"id": save_one(db, undo, file)})
                    except Problem as e:
                        raise Problem(f"Image {i + 1}: {e}") from e
        else:
            for file in files:
                try:
                    with library.transaction() as (db, undo):
                        key = save_one(db, undo, file)
                    results.append({"id": key})
                except Problem as e:
                    results.append({"error": str(e)})
                except storage_errors:
                    results.append(
                        {"error": "Save failed. Check category and disk access."}
                    )
        wake.set()
    return results


class Category(Strict):
    id: int | None = None
    name: str = ""
    confirm: bool = False


@app.post("/api/category")
def category(req: Category):
    with lock:
        check(req.name or req.confirm, "Confirm category deletion.")
        with current().transaction() as (db, undo):
            current().category(db, undo, req.id, req.name)


class Edit(Strict):
    ids: list[str] = Field(min_length=1)
    action: Literal["move", "trash", "restore", "erase", "analyze", "tags"]
    category: int | None = None
    tags: list[str] = Field(default_factory=list)
    confirm: bool = False


@app.post("/api/edit")
def edit(req: Edit):
    with lock:
        remove = []
        with current().transaction() as (db, undo):
            for key in set(req.ids):
                row = one(db, SELECT + " WHERE image_id=?", key)
                match req.action:
                    case "move":
                        current().move(db, undo, row, req.category)
                    case "tags":
                        set_tags(db, key, req.tags)
                    case "trash" | "restore":
                        current().set_trashed(db, undo, row, req.action == "trash")
                    case "erase":
                        check(
                            req.confirm
                            and row["trashed"]
                            and row["analysis_status"] != "processing",
                            "Confirm deletion from Trash after analysis finishes.",
                        )
                        src = current().path(relative(row))
                        tmp = src.with_suffix(".deleting")
                        check(src.is_file(), "Missing original.")
                        move_file(src, tmp)
                        undo.callback(move_file, tmp, src)
                        remove.append(tmp)
                        db.execute("DELETE FROM images WHERE image_id=?", (key,))
                    case "analyze":
                        check(
                            enabled(),
                            "Enable analysis and save a provider key in Settings.",
                        )
                        check(
                            row["analysis_status"]
                            in ("pending", "failed", "interrupted")
                            and not row["trashed"],
                            "Already analyzed or processing.",
                        )
                        db.execute(
                            "UPDATE images SET analysis_status='pending',analysis_error=NULL WHERE image_id=?",
                            (key,),
                        )
        cleanup_failed = False
        for path in remove:
            try:
                path.unlink()
            except OSError:
                cleanup_failed = True
        wake.set()
        check(
            not cleanup_failed,
            "Records removed. Check the library's trash folder for remaining .deleting files.",
        )


class Vocabulary(Strict):
    id: str
    action: Literal["rename", "merge", "delete"]
    value: str = ""
    confirm: bool = False


@app.post("/api/vocabulary")
def vocabulary(req: Vocabulary):
    with lock:
        check(req.action == "rename" or req.confirm, "Confirm this vocabulary change.")
        with current().transaction() as (db, _):
            edit_term(db, req.id, req.action, req.value)


app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True, check_dir=False))


def loopback_socket():
    listener = socket.socket()
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()
    except OSError:
        listener.close()
        raise
    return listener


async def announce_ready(http_server):
    while not http_server.started:
        await asyncio.sleep(0.025)
    print(json.dumps({"url": f"http://127.0.0.1:{port}"}), flush=True)


def watch_launcher(loop, session):
    # The native app owns the writing end. Closing it requests a graceful exit
    # and also covers the launcher being force quit.
    with suppress(OSError):
        os.read(sys.stdin.fileno(), 1)
    with suppress(RuntimeError):
        loop.call_soon_threadsafe(session.request_quit)


async def serve_on_demand(http_server, listener, session):
    threading.Thread(
        target=watch_launcher, args=(asyncio.get_running_loop(), session), daemon=True
    ).start()
    server_task = asyncio.create_task(http_server.serve(sockets=[listener]))
    idle_task = asyncio.create_task(session.wait_until_idle())
    ready_task = asyncio.create_task(announce_ready(http_server))
    try:
        done, _ = await asyncio.wait(
            (server_task, idle_task), return_when=asyncio.FIRST_COMPLETED
        )
        if idle_task in done:
            idle_task.result()
            http_server.should_exit = True
        await server_task
    finally:
        ready_task.cancel()
        idle_task.cancel()


def main():
    import uvicorn

    global cfg, port, browser_sessions
    desktop = sys.argv[1:] == ["--desktop"]
    if not desktop and len(sys.argv) != 1:
        raise SystemExit("Run python -m backend.server to start the local server.")
    try:
        cfg = load_config()
        port = cfg["PORT"]
        if desktop and not (FRONTEND_DIST / "index.html").is_file():
            raise SystemExit("Run ./setup.sh in the project folder first.")
        try:
            listener = loopback_socket()
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                raise SystemExit(
                    f"Port {port} is in use. Stop the other service or change PORT in data/.env."
                ) from None
            raise SystemExit(f"Cannot listen on port {port}: {exc.strerror}") from None
        with listener:
            http_server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    timeout_graceful_shutdown=5 if desktop else None,
                )
            )
            if desktop:
                browser_sessions = BrowserSessions()
                asyncio.run(serve_on_demand(http_server, listener, browser_sessions))
            else:
                http_server.run(sockets=[listener])
    except SystemExit as exc:
        if not desktop:
            raise
        message = (
            exc.code
            if isinstance(exc.code, str)
            else "The local server could not start."
        )
        print(json.dumps({"error": message}), flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
