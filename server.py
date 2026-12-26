import json
import re
import sqlite3
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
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
CONFIG = Path.home() / "Library/Application Support/DesignAtlas/.env"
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


cfg = read(ROOT / ".env.example")
if CONFIG.exists():
    try:
        check(
            not CONFIG.is_symlink() and not CONFIG.parent.is_symlink(), "Invalid config"
        )
        CONFIG.parent.chmod(0o700)
        CONFIG.chmod(0o600)
        cfg.update(read(CONFIG))
    except storage_errors:
        raise SystemExit("Cannot read Design Atlas .env. Check JSON quoting.") from None
port = int(cfg["PORT"])


def persist(**changes):
    check(not CONFIG.parent.is_symlink(), "Unsafe config folder.")
    new = cfg | changes
    CONFIG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    CONFIG.parent.chmod(0o700)
    atomic(
        CONFIG,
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
    if cfg["LIBRARY_PATH"]:
        try:
            lib = Library(cfg["LIBRARY_PATH"])
        except Problem as e:
            issue = str(e)
        except storage_errors:
            issue = "Library unavailable. Check drive, files and permissions."
    stop.clear()
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    wake.set()
    yield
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
    try:
        r = await call_next(request)
    except Exception:  # noqa: BLE001 - keep internal errors and credentials out of HTTP responses
        return error("Operation failed. Check library access and file conflicts.", 409)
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
def health():
    return {"ok": True}


@app.get("/api/state")
def state(tag: str | None = None):
    with lock:
        result = {
            "path": cfg["LIBRARY_PATH"]
            or str(Path.home() / "Documents/Design Atlas Data"),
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
                    issue="Library unavailable. Reconnect your drive and reopen."
                )
        return result


class Open(Strict):
    path: str
    create: bool = False


@app.post("/api/open")
def choose(req: Open):
    global lib, issue, warning
    with lock:
        check(not busy, "Wait for current analysis to finish.")
        path = Path(req.path).resolve()
        check(
            not CONFIG.is_relative_to(path) and not path.is_relative_to(CONFIG.parent),
            "Choose a separate library folder.",
        )
        check(
            not (req.create and str(path) == cfg["LIBRARY_PATH"]),
            "Reconnect the existing library or use another folder.",
        )
        candidate = Library(req.path, req.create)
        persist(
            LIBRARY_PATH=str(candidate.root),
            ENABLED=cfg["ENABLED"] and str(candidate.root) == cfg["LIBRARY_PATH"],
        )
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

if __name__ == "__main__":
    import socket

    import uvicorn

    # Bind before starting the worker, so a second launch cannot pick up jobs.
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen()
        uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False)
        ).run(sockets=[sock])
