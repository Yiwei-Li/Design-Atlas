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

IMAGE_SCHEMA = """
CREATE TABLE images(image_id TEXT PRIMARY KEY,
 category_id INTEGER REFERENCES categories(id) NOT NULL, file_ext TEXT CHECK(file_ext IN ('jpg','png','webp')),
 imported_at TEXT, source_url TEXT, analysis_text TEXT,
 palette_json TEXT CHECK(json_type(palette_json)='array'),
 analysis_status TEXT DEFAULT 'pending' CHECK(analysis_status IN ('pending','processing','completed','failed','interrupted')),
 analysis_error TEXT)
"""
TRASH_SCHEMA = """
CREATE TABLE trash(image_id TEXT PRIMARY KEY NOT NULL REFERENCES images(image_id) ON DELETE CASCADE)
"""
IMAGE_TAGS_SCHEMA = """
CREATE TABLE image_tags(
 image_id TEXT NOT NULL REFERENCES images(image_id) ON DELETE CASCADE,
 tag_id TEXT NOT NULL REFERENCES vocabulary(tag_id) ON DELETE CASCADE,
 PRIMARY KEY(image_id, tag_id))
"""
IMAGE_INDEX = "CREATE INDEX by_category ON images(category_id)"
TAG_INDEX = "CREATE INDEX by_tag ON image_tags(tag_id)"
SCHEMA = f"""
BEGIN;
CREATE TABLE categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE,
 slug TEXT UNIQUE COLLATE NOCASE, created_at TEXT);
CREATE TABLE vocabulary(tag_id TEXT PRIMARY KEY, term TEXT, normalized TEXT UNIQUE,
 definition TEXT, kind TEXT, created_at TEXT);
{IMAGE_SCHEMA};
{TRASH_SCHEMA};
{IMAGE_TAGS_SCHEMA};
{IMAGE_INDEX};
{TAG_INDEX};
PRAGMA user_version=3;
"""
SELECT = (
    "SELECT images.*, slug, trash.image_id IS NOT NULL AS trashed "
    "FROM images JOIN categories ON category_id=categories.id "
    "LEFT JOIN trash USING (image_id)"
)
LIMIT = 16 * 1024 * 1024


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
    folder = "trash" if r.get("trashed") else f"images/{r['slug']}"
    return f"{folder}/{r['image_id']}.{r['file_ext']}"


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
    check(len(data) <= LIMIT, "Maximum file size is 16 MB.")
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


def add_term(db, term):
    n = normalize(term)
    check(n, "Invalid term.")
    existing = db.execute(
        "SELECT tag_id FROM vocabulary WHERE normalized=?", (n,)
    ).fetchone()
    if existing:
        return existing[0]
    key = uid()
    db.execute(
        "INSERT INTO vocabulary(tag_id,term,normalized,definition,kind,created_at) "
        "VALUES(?,?,?,'','',?)",
        (key, term, n, now()),
    )
    return key


def set_tags(db, key, ids):
    check(set(ids) <= {r["tag_id"] for r in tags(db)}, "Unknown vocabulary ID.")
    db.execute("DELETE FROM image_tags WHERE image_id=?", (key,))
    db.executemany(
        "INSERT INTO image_tags(image_id,tag_id) VALUES(?,?)",
        ((key, tag) for tag in dict.fromkeys(ids)),
    )


def image_tag_ids(db, key):
    return [
        row[0]
        for row in db.execute("SELECT tag_id FROM image_tags WHERE image_id=?", (key,))
    ]


def edit_term(db, key, action, value):
    one(db, "SELECT tag_id FROM vocabulary WHERE tag_id=?", key)
    if action == "rename":
        n = normalize(value)
        check(
            n
            and len(value) <= 100
            and not db.execute(
                "SELECT 1 FROM vocabulary WHERE normalized=? AND tag_id<>?", (n, key)
            ).fetchone(),
            "Invalid or duplicate name.",
        )
        db.execute(
            "UPDATE vocabulary SET term=?,normalized=? WHERE tag_id=?",
            (value, n, key),
        )
        return
    if action == "merge":
        check(key != value, "Choose a different term.")
        one(db, "SELECT tag_id FROM vocabulary WHERE tag_id=?", value)
        db.execute(
            "INSERT OR IGNORE INTO image_tags(image_id,tag_id) "
            "SELECT image_id, ? FROM image_tags WHERE tag_id=?",
            (value, key),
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
        self.db = self.root / "design_atlas.db"
        if create:
            check(
                not self.root.exists()
                or (self.root.is_dir() and not any(self.root.iterdir())),
                "Create requires an empty or new folder. Use Open for existing libraries.",
            )
            self.root.mkdir(exist_ok=True, mode=0o700)
            (self.root / "images").mkdir()
            (self.root / "trash").mkdir()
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
        with self.transaction() as (db, undo):
            version = db.execute("PRAGMA user_version").fetchone()[0]
            check(version in (1, 2, 3), "Unsupported library version.")
            if version == 1:
                self.upgrade(db, undo)
            if version < 3:
                db.execute("ALTER TABLE vocabulary DROP COLUMN chinese")
                db.execute("ALTER TABLE vocabulary DROP COLUMN aliases_json")
                db.execute("PRAGMA user_version=3")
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
            for file in self.path("trash").iterdir():
                if file.name == ".DS_Store":
                    continue
                check(file.is_file() and not file.is_symlink(), "Unsafe file in Trash.")
                actual.add(file.relative_to(self.root).as_posix())
            check(
                not folders and expected == actual,
                "Repair library and reconnect. First mismatch: "
                + next(iter((expected ^ actual) | folders), ""),
            )
            db.execute(
                "UPDATE images SET analysis_status='interrupted' WHERE analysis_status='processing'"
            )

    def upgrade(self, db, undo):
        folder = self.path("trash")
        if not folder.exists():
            folder.mkdir()
            undo.callback(folder.rmdir)
        check(folder.is_dir(), "Trash folder unavailable.")
        db.execute("ALTER TABLE images RENAME TO legacy_images")
        db.execute(IMAGE_SCHEMA)
        retained = (
            "image_id,category_id,file_ext,imported_at,source_url,analysis_text,"
            "palette_json,analysis_status,analysis_error"
        )
        db.execute(f"INSERT INTO images({retained}) SELECT {retained} FROM legacy_images")
        db.execute(IMAGE_TAGS_SCHEMA)
        db.execute(
            "INSERT INTO image_tags(image_id,tag_id) "
            "SELECT DISTINCT image_id, value FROM legacy_images JOIN json_each(tag_ids_json)"
        )
        db.execute(TRASH_SCHEMA)
        db.execute(
            "INSERT INTO trash SELECT image_id FROM legacy_images WHERE deleted_at IS NOT NULL"
        )
        for row in rows(db, SELECT + " WHERE trashed"):
            src = self.path(relative(dict(row, trashed=False)))
            dst = self.path(relative(row))
            # A prior process can exit after the rename but before the SQL commit.
            if src.exists() or not dst.is_file():
                self.move_original(src, dst, undo)
        db.execute("DROP TABLE legacy_images")
        db.execute(IMAGE_INDEX)
        db.execute(TAG_INDEX)
        db.execute("PRAGMA user_version=2")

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
            return
        slug = slugify(name)
        if old != slug:
            check(
                not db.execute(
                    "SELECT 1 FROM categories WHERE slug=?", (slug,)
                ).fetchone(),
                "That category name or folder is already in use.",
            )
            dst = self.path("images/" + slug)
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

    def save(self, db, undo, data, category, source):
        ext, colors = palette(data)
        key = uid()
        db.execute(
            "INSERT INTO images(image_id,category_id,file_ext,imported_at,source_url,palette_json) VALUES(?,?,?,?,?,?)",
            (
                key,
                category,
                ext,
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

    def move_original(self, src, dst, undo):
        check(src.is_file(), "Original missing.")
        move_file(src, dst)
        undo.callback(move_file, dst, src)

    def move(self, db, undo, r, category):
        check(not r["trashed"], "Restore this image before moving it.")
        if r["category_id"] == category:
            return
        slug = one(db, "SELECT slug FROM categories WHERE id=?", category)["slug"]
        src = self.path(relative(r))
        dst = self.path(relative(dict(r, slug=slug)))
        self.move_original(src, dst, undo)
        key = r["image_id"]
        db.execute("UPDATE images SET category_id=? WHERE image_id=?", (category, key))
        check(
            dst.is_file()
            and not src.exists()
            and relative(one(db, SELECT + " WHERE image_id=?", key))
            == dst.relative_to(self.root).as_posix(),
            "Move verification failed.",
        )

    def set_trashed(self, db, undo, row, trashed):
        if bool(row["trashed"]) == trashed:
            return
        src = self.path(relative(row))
        dst = self.path(relative(dict(row, trashed=trashed)))
        self.move_original(src, dst, undo)
        if trashed:
            db.execute("INSERT INTO trash(image_id) VALUES(?)", (row["image_id"],))
        else:
            db.execute("DELETE FROM trash WHERE image_id=?", (row["image_id"],))

    def snapshot(self, tag=None):
        check(self.path("images").is_dir(), "Images folder unavailable.")
        with self.connect() as db:
            query = (
                SELECT
                + (
                    " WHERE EXISTS (SELECT 1 FROM image_tags "
                    "WHERE image_tags.image_id=images.image_id AND tag_id=?)"
                    if tag
                    else ""
                )
                + " ORDER BY imported_at DESC"
            )
            images = rows(db, query, (tag,) if tag else ())
            vocab = tags(db)
            links = {r["image_id"]: [] for r in images}
            for image_id, tag_id in db.execute(
                "SELECT image_id,tag_id FROM image_tags JOIN vocabulary USING(tag_id) "
                "ORDER BY vocabulary.term COLLATE NOCASE"
            ):
                if image_id in links:
                    links[image_id].append(tag_id)
            for r in images:
                r["path"] = relative(r)
                r["trashed"] = bool(r["trashed"])
                r["tag_ids"] = links[r["image_id"]]
            for r in images + vocab:
                for k in list(r):
                    if k.endswith("_json"):
                        r[k[:-5]] = json.loads(r.pop(k))
            return {
                "images": images,
                "vocabulary": vocab,
                "categories": rows(db, "SELECT * FROM categories ORDER BY id"),
            }
