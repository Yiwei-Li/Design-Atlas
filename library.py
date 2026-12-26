"""Private library. All callers serialize access, including reads during moves."""

import json
import os
import re
import sqlite3
import tempfile
import unicodedata
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

SCHEMA = """
BEGIN;
CREATE TABLE categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE,
 slug TEXT UNIQUE COLLATE NOCASE, created_at TEXT);
CREATE TABLE vocabulary(tag_id TEXT PRIMARY KEY, term TEXT, normalized TEXT UNIQUE,
 chinese TEXT, definition TEXT, kind TEXT, aliases_json TEXT CHECK(json_type(aliases_json)='array'), created_at TEXT);
CREATE TABLE images(image_id TEXT PRIMARY KEY, upload_id TEXT, upload_order INTEGER,
 category_id INTEGER REFERENCES categories(id) NOT NULL, file_ext TEXT CHECK(file_ext IN ('jpg','png','webp')),
 original_filename TEXT, imported_at TEXT, favorite INTEGER DEFAULT 0, source_url TEXT,
 title TEXT, analysis_text TEXT, palette_json TEXT CHECK(json_type(palette_json)='array'),
 tag_ids_json TEXT DEFAULT '[]' CHECK(json_type(tag_ids_json)='array'),
 analysis_status TEXT DEFAULT 'pending' CHECK(analysis_status IN ('pending','processing','completed','failed','interrupted')),
 analysis_error TEXT, analysis_provider TEXT, analysis_model TEXT, analyzed_at TEXT, deleted_at TEXT);
CREATE INDEX grouped ON images(upload_id,upload_order);
CREATE INDEX by_category ON images(category_id);
PRAGMA user_version=1;
"""
SELECT = "SELECT images.*,slug FROM images JOIN categories ON category_id=categories.id"
LIMIT = 32 * 1024 * 1024


class Problem(Exception):
    pass


def check(ok, message):
    if not ok:
        raise Problem(message)


def now():
    return datetime.now(UTC).isoformat()


def uid():
    return str(uuid4())


def atomic(path, text):
    check(not path.is_symlink(), "Unsafe destination.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(text.encode())
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def normalize(s):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", s).casefold()))


def slugify(name):
    check(
        0 < len(name) <= 60 and all(c.isalnum() or c in " -_" for c in name),
        "Use letters, numbers, spaces or hyphens.",
    )
    slug = normalize(name).replace(" ", "-")
    check(
        slug
        and len(slug) <= 60
        and slug
        not in {
            "vocabulary",
            "images",
            "catalog",
            "design-atlas",
            "con",
            "aux",
            "nul",
            "prn",
        },
        "Reserved or empty category name.",
    )
    return slug


def relative(r):
    check(
        slugify(r["slug"]) == r["slug"]
        and re.fullmatch("[a-f0-9-]{36}", r["image_id"])
        and r["file_ext"] in ("jpg", "png", "webp"),
        "Unsafe library record.",
    )
    return f"images/{r['slug']}/{r['image_id']}.{r['file_ext']}"


def picture(data, size):
    with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as im:
        check(
            im.width * im.height <= 40000000 and max(im.size) <= 16000,
            "Image dimensions too large.",
        )
        ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[im.format]
        im.load()
        ImageOps.exif_transpose(im, in_place=True)
        im.thumbnail((size, size))
        img = im.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.getchannel("A"))
        return ext, bg


def palette(data):
    check(len(data) <= LIMIT, "Maximum file size is 32 MB.")
    try:
        ext, img = picture(data, 180)
    except Problem:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Problem("Cannot decode this JPEG, PNG or WebP.") from None
    q = img.quantize(6)
    colors = q.getpalette()
    return ext, list(
        dict.fromkeys(
            "#{:02X}{:02X}{:02X}".format(*tuple(colors[i * 3 : i * 3 + 3]))
            for count, i in sorted(q.getcolors(), reverse=True)
        )
    )


def rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def one(db, sql, *args):
    r = db.execute(sql, args).fetchone()
    check(r, "Record no longer exists.")
    return dict(r)


def tags(db):
    return rows(db, "SELECT * FROM vocabulary ORDER BY term COLLATE NOCASE")


def add_term(db, t):
    names = {normalize(n) for n in [t.term, *t.aliases]}
    check(all(names), "Invalid term.")
    hits = {
        r["tag_id"]
        for r in tags(db)
        if names.intersection(
            [r["normalized"], *map(normalize, json.loads(r["aliases_json"]))]
        )
    }
    check(len(hits) <= 1, "Ambiguous aliases.")
    if hits:
        return hits.pop()
    key = uid()
    db.execute(
        "INSERT INTO vocabulary VALUES(?,?,?,?,?,?,?,?)",
        (
            key,
            t.term,
            normalize(t.term),
            t.chinese,
            t.definition,
            t.kind,
            json.dumps(t.aliases),
            now(),
        ),
    )
    return key


def set_tags(db, key, ids):
    check(set(ids) <= {r["tag_id"] for r in tags(db)}, "Unknown vocabulary ID.")
    db.execute(
        "UPDATE images SET tag_ids_json=? WHERE image_id=?",
        (json.dumps(list(dict.fromkeys(ids))), key),
    )


def edit_term(db, key, action, value):
    old = one(db, "SELECT * FROM vocabulary WHERE tag_id=?", key)
    if action == "rename":
        n = normalize(value)
        check(
            n
            and len(value) <= 100
            and not any(
                r["tag_id"] != key
                and n
                in [r["normalized"], *map(normalize, json.loads(r["aliases_json"]))]
                for r in tags(db)
            ),
            "Invalid or duplicate name.",
        )
        aliases = json.loads(old["aliases_json"])
        if n != old["normalized"]:
            aliases.append(old["term"])
        db.execute(
            "UPDATE vocabulary SET term=?,normalized=?,aliases_json=? WHERE tag_id=?",
            (value, n, json.dumps([a for a in aliases if normalize(a) != n]), key),
        )
        return
    if action == "merge":
        check(key != value, "Choose a different term.")
        target = one(db, "SELECT * FROM vocabulary WHERE tag_id=?", value)
        aliases = (
            json.loads(target["aliases_json"])
            + [old["term"]]
            + json.loads(old["aliases_json"])
        )
        db.execute(
            "UPDATE vocabulary SET aliases_json=? WHERE tag_id=?",
            (json.dumps(aliases), value),
        )
    for r in rows(
        db,
        "SELECT * FROM images WHERE ? IN (SELECT value FROM json_each(tag_ids_json))",
        (key,),
    ):
        set_tags(
            db,
            r["image_id"],
            [
                v if v != key else value
                for v in json.loads(r["tag_ids_json"])
                if v != key or action == "merge"
            ],
        )
    db.execute("DELETE FROM vocabulary WHERE tag_id=?", (key,))


def move_file(src, dst):
    check(
        src.exists() and not src.is_symlink() and not os.path.lexists(dst),
        "Missing original or destination already exists.",
    )
    # macOS renamex_np with RENAME_EXCL also rejects racing destinations.
    if os.uname().sysname == "Darwin":
        import ctypes

        if ctypes.CDLL(None).renamex_np(os.fsencode(src), os.fsencode(dst), 4):
            raise Problem("Cannot move file. Check destination and permissions.")
    else:
        src.rename(dst)


class Library:
    def __init__(self, path, create=False):
        p = Path(path)
        check(
            p.is_absolute() and ".." not in p.parts and not p.is_symlink(),
            "Choose an absolute, direct folder path.",
        )
        self.root = p.resolve()
        check(p == self.root, "Use the real folder path without symbolic links.")
        repo = Path(__file__).resolve().parent
        check(
            not self.root.is_relative_to(repo) and not repo.is_relative_to(self.root),
            "Keep your library separate from the project.",
        )
        self.db = self.root / "design_atlas.db"
        if create:
            check(
                not self.root.exists()
                or (self.root.is_dir() and not any(self.root.iterdir())),
                "Create requires an empty or new folder. Use Open for existing libraries.",
            )
            self.root.mkdir(exist_ok=True, mode=0o700)
            (self.root / "images").mkdir()
            self.db.touch(exist_ok=False)
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                db.executescript(SCHEMA)
                for name in ["Architecture", "Interior Design", "Art"]:
                    (self.root / "images" / slugify(name)).mkdir()
                    db.execute(
                        "INSERT INTO categories(name,slug,created_at) VALUES(?,?,?)",
                        (name, slugify(name), now()),
                    )
        check(
            self.path("design_atlas.db").is_file(),
            "Database unavailable. Reconnect the drive or open the folder containing design_atlas.db.",
        )
        self.identity = self.db.stat()
        with self.transaction() as (db, _):
            check(
                db.execute("PRAGMA user_version").fetchone()[0] == 1,
                "Unsupported library version.",
            )
            expected = {relative(r) for r in rows(db, SELECT)}
            folders = {r["slug"] for r in rows(db, "SELECT slug FROM categories")}
            check(
                all(slugify(slug) == slug for slug in folders),
                "Unsafe category in database.",
            )
            check(
                not db.execute("PRAGMA foreign_key_check").fetchone(),
                "Invalid category reference. Restore a consistent backup.",
            )
            actual = set()
            for folder in self.path("images").iterdir():
                if folder.name == ".DS_Store":
                    continue
                check(
                    unicodedata.normalize("NFC", folder.name) in folders
                    and folder.is_dir()
                    and not folder.is_symlink(),
                    "Unexpected image folder. Check category names and reconnect.",
                )
                folders.remove(unicodedata.normalize("NFC", folder.name))
                for file in folder.iterdir():
                    if file.name == ".DS_Store":
                        continue
                    check(
                        file.is_file() and not file.is_symlink(),
                        "Unsafe file in library.",
                    )
                    actual.add(
                        unicodedata.normalize(
                            "NFC", file.relative_to(self.root).as_posix()
                        )
                    )
            check(
                not folders and expected == actual,
                "Repair library and reconnect. First mismatch: "
                + next(iter((expected ^ actual) | folders), ""),
            )
            self.path("catalog").mkdir(exist_ok=True)
            db.execute(
                "UPDATE images SET analysis_status='interrupted' WHERE analysis_status='processing'"
            )
        self.catalogs()

    def path(self, rel):
        p = self.root / rel
        check(
            p.resolve() == p and p.is_relative_to(self.root) and ".." not in p.parts,
            "Unsafe library path.",
        )
        return p

    @contextmanager
    def connect(self):
        check(
            self.path("design_atlas.db").is_file()
            and os.path.samestat(self.identity, self.db.stat()),
            "Library disconnected. Reconnect in Settings.",
        )
        for suffix in ["-journal", "-wal", "-shm"]:
            self.path("design_atlas.db" + suffix)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=rw", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            yield db

    @contextmanager
    def transaction(self):
        with self.connect() as db, ExitStack() as undo:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db, undo
                db.commit()
            except BaseException:
                db.rollback()
                raise
            undo.pop_all()

    def category(self, db, undo, key, name):
        old = (
            one(db, "SELECT slug FROM categories WHERE id=?", key)["slug"]
            if key
            else None
        )
        if not name:
            check(
                old
                and not db.execute(
                    "SELECT 1 FROM images WHERE category_id=?", (key,)
                ).fetchone(),
                "Move or remove all images, including trash, first.",
            )
            folder = self.path("images/" + old)
            folder.rmdir()
            undo.callback(folder.mkdir)
            db.execute("DELETE FROM categories WHERE id=?", (key,))
            return old
        slug = slugify(name)
        if old != slug:
            check(
                not db.execute(
                    "SELECT 1 FROM categories WHERE slug=?", (slug,)
                ).fetchone(),
                "That category name or folder is already in use.",
            )
            dst = self.path("images/" + slug)
            check(
                not os.path.lexists(self.path("catalog/" + slug + ".md")),
                "Catalog already exists.",
            )
            if old:
                src = self.path("images/" + old)
                check(src.is_dir(), "Category folder unavailable.")
                move_file(src, dst)
                undo.callback(move_file, dst, src)
            else:
                dst.mkdir()
                undo.callback(dst.rmdir)
        if old:
            db.execute(
                "UPDATE categories SET name=?,slug=? WHERE id=?", (name, slug, key)
            )
        else:
            db.execute(
                "INSERT INTO categories(name,slug,created_at) VALUES(?,?,?)",
                (name, slug, now()),
            )
        if old != slug:
            return old

    def save(self, db, undo, data, filename, category, group, order, source):
        ext, colors = palette(data)
        key = uid()
        db.execute(
            "INSERT INTO images(image_id,upload_id,upload_order,category_id,file_ext,original_filename,imported_at,source_url,palette_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                key,
                group,
                order,
                category,
                ext,
                filename,
                now(),
                source,
                json.dumps(colors),
            ),
        )
        dst = self.path(relative(one(db, SELECT + " WHERE image_id=?", key)))
        with dst.open("xb") as f:
            undo.callback(dst.unlink)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return key

    def move(self, db, undo, key, category):
        r = one(db, SELECT + " WHERE image_id=?", key)
        if r["category_id"] == category:
            return
        slug = one(db, "SELECT slug FROM categories WHERE id=?", category)["slug"]
        src = self.path(relative(r))
        dst = self.path(relative(dict(r, slug=slug)))
        check(src.is_file(), "Original missing.")
        move_file(src, dst)
        undo.callback(move_file, dst, src)
        db.execute("UPDATE images SET category_id=? WHERE image_id=?", (category, key))
        check(
            dst.is_file()
            and not src.exists()
            and relative(one(db, SELECT + " WHERE image_id=?", key))
            == dst.relative_to(self.root).as_posix(),
            "Move verification failed.",
        )

    def snapshot(self, tag=None):
        check(self.path("images").is_dir(), "Images folder unavailable.")
        with self.connect() as db:
            query = (
                SELECT
                + (
                    " WHERE ? IN (SELECT value FROM json_each(tag_ids_json))"
                    if tag
                    else ""
                )
                + " ORDER BY imported_at DESC"
            )
            images = rows(db, query, (tag,) if tag else ())
            vocab = tags(db)
            for r in images:
                r["path"] = relative(r)
            for r in images + vocab:
                for k in list(r):
                    if k.endswith("_json"):
                        r[k[:-5]] = json.loads(r.pop(k))
            return {
                "images": images,
                "vocabulary": vocab,
                "categories": rows(db, "SELECT * FROM categories ORDER BY id"),
            }

    def catalogs(self, obsolete=None):
        data = self.snapshot()
        self.path("catalog").mkdir(exist_ok=True)

        def write(slug, lines):
            path = self.path("catalog/" + slug + ".md")
            text = "\n\n".join(lines) + "\n"
            if not path.exists() or path.read_bytes() != text.encode():
                atomic(path, text)

        def esc(text):
            return re.sub(
                r"([\\`*_{}\[\]()<>#+!|~&-])", r"\\\1", " ".join((text or "").split())
            )

        terms = {}
        lines = ["# Vocabulary"]
        for t in data["vocabulary"]:
            terms[t["tag_id"]] = esc(t["term"])
            lines.extend(
                [
                    "## " + esc(t["term"]) + " · " + esc(t["chinese"]),
                    esc(t["kind"]),
                    esc(t["definition"]),
                    "Aliases: " + esc(", ".join(t["aliases"])),
                ]
            )
        write("vocabulary", lines)
        for c in data["categories"]:
            lines = ["# " + esc(c["name"])]
            groups = {}
            for r in data["images"]:
                if not r["deleted_at"] and r["category_id"] == c["id"]:
                    groups.setdefault(r["upload_id"], []).append(r)
            for group, items in groups.items():
                lines.append("## Upload " + group)
                for r in sorted(items, key=lambda i: i["upload_order"]):
                    lines.extend(
                        [
                            "### " + esc(r["title"] or r["original_filename"]),
                            f"Image {r['image_id']} · {r['imported_at']} · Favorite: {'yes' if r['favorite'] else 'no'}",
                            f"![Image](../{r['path']})",
                            "Tags: " + ", ".join(terms[t] for t in r["tag_ids"]),
                            "Palette: " + " ".join(r["palette"]),
                        ]
                    )
                    if r["source_url"]:
                        lines.append("Source: <" + r["source_url"] + ">")
                    lines.append(esc(r["analysis_text"] or r["analysis_status"]))
            write(c["slug"], lines)
        if obsolete:
            self.path("catalog/" + obsolete + ".md").unlink(missing_ok=True)
