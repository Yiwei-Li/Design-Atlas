import asyncio
import errno
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

import analysis
from analysis import Strict
from library import (
    LIMIT,
    SELECT,
    Library,
    Problem,
    add_term,
    atomic,
    check,
    edit_term,
    move_file,
    now,
    one,
    relative,
    set_tags,
    tags,
    uid,
)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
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
    defaults = read(ROOT / ".env.example")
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
            "Cannot read data/.env. Use the format in .env.example and a port between 1024 and 65535."
        ) from None
    return defaults


cfg = read(ROOT / ".env.example")
port = cfg["PORT"]


class BrowserSessions:
    """Track pages and HTTP requests for a Dock-launched server."""

    def __init__(self):
        self.pages = 0
        self.requests = 0
        self.idle_until = monotonic() + STARTUP_GRACE
        self.closing = asyncio.Event()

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
                if (
                    not (self.pages or self.requests or busy)
                    and monotonic() >= self.idle_until
                ):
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


def refresh(obsolete=None):
    global warning
    try:
        current().catalogs(obsolete)
        warning = ""
    except storage_errors:
        warning = "Changes saved. Catalog update failed. Check disk access and rebuild in Settings."


def process():
    global busy
    with lock:
        if not lib or not enabled() or busy:
            return False
        if browser_sessions is not None and (
            stop.is_set() or not browser_sessions.pages
        ):
            return False
        library = lib
        settings = cfg.copy()
        with library.transaction() as (db, _):
            row = db.execute(
                SELECT
                + " WHERE analysis_status='pending' AND deleted_at IS NULL ORDER BY imported_at LIMIT 1"
            ).fetchone()
            if not row:
                return False
            key = row["image_id"]
            vocab = [
                {k: v for k, v in t.items() if k not in ("normalized", "created_at")}
                for t in tags(db)
            ]
            for t in vocab:
                t["aliases"] = json.loads(t.pop("aliases_json"))
            category = one(
                db, "SELECT name FROM categories WHERE id=?", row["category_id"]
            )["name"]
            db.execute(
                "UPDATE images SET analysis_status='processing' WHERE image_id=?",
                (key,),
            )
        busy = True
    try:
        try:
            with lock, library.connect() as db:
                latest = one(db, SELECT + " WHERE image_id=?", key)
                data = library.path(relative(latest)).read_bytes()
            if browser_sessions is not None and not browser_sessions.pages:
                # The last page closed while we were preparing the image.
                # Put it back since no provider request has been made.
                with lock, library.transaction() as (db, _):
                    db.execute(
                        "UPDATE images SET analysis_status='pending' WHERE image_id=?",
                        (key,),
                    )
                return False
            result = analysis.request(
                settings,
                data=data,
                category=category,
                palette=json.loads(row["palette_json"]),
                vocab=vocab,
            )
            provider = settings["ACTIVE_PROVIDER"]
            with lock, library.transaction() as (db, _):
                image = one(db, "SELECT tag_ids_json FROM images WHERE image_id=?", key)
                ids = result.existing_tag_ids + [
                    add_term(db, t) for t in result.proposed_new_tags
                ]
                set_tags(db, key, json.loads(image["tag_ids_json"]) + ids)
                db.execute(
                    "UPDATE images SET analysis_status='completed',title=?,analysis_text=?,analysis_provider=?,analysis_model=?,analyzed_at=?,analysis_error=NULL WHERE image_id=?",
                    (
                        result.title,
                        result.analysis,
                        provider,
                        settings[provider + "_MODEL"],
                        now(),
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
            refresh()
    return True


def worker():
    while not stop.is_set():
        wake.wait()
        wake.clear()
        try:
            while not stop.is_set() and process():
                pass
        except storage_errors:
            global warning
            warning = "Analysis paused. Check library access and reconnect."


@asynccontextmanager
async def lifespan(app):
    global lib, issue
    lib, issue = None, ""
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
    if request.url.path == "/api/import" and (
        not h.get("content-length", "").isdigit()
        or int(h["content-length"]) > LIMIT * 10 + 1048576
    ):
        return error("Batch too large. Limit 320 MB.", 413)
    session = browser_sessions if request.url.path != "/api/session" else None
    if session is not None:
        session.requests += 1
    try:
        r = await call_next(request)
    except Exception:  # noqa: BLE001 - keep internal errors and credentials out of HTTP responses
        return error("Operation failed. Check library access and file conflicts.", 409)
    finally:
        if session is not None:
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
async def health(request: Request):
    status = {
        "ok": True,
        "service": "design-atlas",
        "instance": INSTANCE,
        "pid": os.getpid(),
    }
    session = browser_sessions
    if request.headers.get("x-atlas-launch") == INSTANCE and session is not None:
        if session.closing.is_set():
            return JSONResponse(status, status_code=503)
        if not session.pages:
            session.idle_until = max(session.idle_until, monotonic() + STARTUP_GRACE)
    return status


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


class Settings(Strict):
    provider: Literal["OPENAI", "ANTHROPIC"]
    model: str = Field(pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,119}$")
    key: str = Field(default="", max_length=512)
    delete: bool = False
    enabled: bool


@app.post("/api/settings")
def settings(s: Settings):
    with lock:
        check(not s.key or re.fullmatch("[!-~]{8,512}", s.key), "Enter a valid key.")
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


@app.post("/api/rebuild")
def rebuild():
    with lock:
        refresh()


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
    separate: bool = Form(False),
    source: str = Form(""),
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
    group = uid()
    results = []
    with lock:
        library = current()
        for i, file in enumerate(files):
            try:
                with library.transaction() as (db, undo):
                    key = library.save(
                        db,
                        undo,
                        file.file.read(LIMIT + 1),
                        re.split(r"[/\\]", file.filename or "Image")[-1][:255],
                        category,
                        uid() if separate else group,
                        0 if separate else i,
                        source,
                    )
                results.append({"id": key})
            except Problem as e:
                results.append({"error": str(e)})
            except storage_errors:
                results.append(
                    {"error": "Save failed. Check category and disk access."}
                )
        refresh()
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
            old = current().category(db, undo, req.id, req.name)
        refresh(old)


class Edit(Strict):
    ids: list[str] = Field(min_length=1)
    action: Literal["move", "favorite", "trash", "restore", "erase", "analyze", "tags"]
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
                        current().move(db, undo, key, req.category)
                    case "tags":
                        set_tags(db, key, req.tags)
                    case "favorite":
                        db.execute(
                            "UPDATE images SET favorite=1-favorite WHERE image_id=?",
                            (key,),
                        )
                    case "trash" | "restore":
                        db.execute(
                            "UPDATE images SET deleted_at=? WHERE image_id=?",
                            (now() if req.action == "trash" else None, key),
                        )
                    case "erase":
                        check(
                            req.confirm
                            and row["deleted_at"]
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
                            and not row["deleted_at"],
                            "Already analyzed or processing.",
                        )
                        db.execute(
                            "UPDATE images SET analysis_status='pending',analysis_error=NULL WHERE image_id=?",
                            (key,),
                        )
        for path in remove:
            try:
                path.unlink()
            except OSError:
                raise Problem(
                    "Record removed but the .deleting file needs manual recovery. See README."
                ) from None
        refresh()
        wake.set()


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
        refresh()


app.mount("/", StaticFiles(directory=ROOT / "dist", html=True, check_dir=False))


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


def launch_backend():
    """Start one backend per address and return the URL once it is ready."""
    if not (ROOT / "dist/index.html").is_file():
        raise SystemExit("Run ./setup.sh in the project folder first.")
    url = f"http://127.0.0.1:{port}"
    conflict = (
        f"Port {port} is in use. Change PORT in data/.env or stop the other service."
    )
    child = None
    deadline = monotonic() + STARTUP_GRACE
    with httpx.Client(timeout=0.5, trust_env=False) as client:
        while monotonic() < deadline:
            if child is None:
                try:
                    listener = loopback_socket()
                except OSError as exc:
                    if exc.errno != errno.EADDRINUSE:
                        raise SystemExit(
                            f"Cannot open port {port}: {exc.strerror}"
                        ) from None
                else:
                    with listener:
                        fd = listener.fileno()
                        child = subprocess.Popen(
                            [
                                sys.executable,
                                str(ROOT / "server.py"),
                                "--serve",
                                str(fd),
                            ],
                            pass_fds=(fd,),
                            start_new_session=True,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
            if child is not None and child.poll() is not None:
                raise SystemExit(
                    "Design Atlas could not start. See README.md for debugging."
                )
            try:
                response = client.get(
                    url + "/health", headers={"X-Atlas-Launch": INSTANCE}
                )
            except httpx.RequestError:
                sleep(0.1)
                continue
            try:
                ours = response.json().get("instance") == INSTANCE
            except (AttributeError, ValueError):
                ours = False
            if not ours:
                raise SystemExit(conflict)
            if response.is_success:
                return url
            sleep(0.1)
    raise SystemExit(
        conflict
        if child is None
        else "Design Atlas took too long to start. See README.md."
    )


async def serve_on_demand(http_server, listener):
    server_task = asyncio.create_task(http_server.serve(sockets=[listener]))
    idle_task = asyncio.create_task(browser_sessions.wait_until_idle())
    try:
        done, _ = await asyncio.wait(
            (server_task, idle_task), return_when=asyncio.FIRST_COMPLETED
        )
        if idle_task in done:
            idle_task.result()
            http_server.should_exit = True
        await server_task
    finally:
        idle_task.cancel()


if __name__ == "__main__":
    cfg = load_config()
    port = cfg["PORT"]
    if sys.argv[1:] == ["--open"]:
        subprocess.run(["/usr/bin/open", "-a", "Google Chrome", launch_backend()], check=True)
        sys.exit()

    import uvicorn

    on_demand = len(sys.argv) == 3 and sys.argv[1] == "--serve"
    if not on_demand and len(sys.argv) != 1:
        raise SystemExit("Use server.py to debug or server.py --open to launch Safari.")
    http_server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,
            timeout_graceful_shutdown=5 if on_demand else None,
        )
    )
    if on_demand:
        with socket.socket(fileno=int(sys.argv[2])) as sock:
            check(sock.getsockname() == ("127.0.0.1", port), "Unexpected listener.")
            browser_sessions = BrowserSessions()
            asyncio.run(serve_on_demand(http_server, sock))
    else:
        with loopback_socket() as sock:
            http_server.run(sockets=[sock])
