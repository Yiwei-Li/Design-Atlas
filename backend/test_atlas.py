"""Local-only integration checks. Each test owns a temporary data directory."""

import asyncio
import base64
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from . import analysis, library, server


class Atlas(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="Atlas tests ")
        self.addCleanup(folder.cleanup)
        data = Path(folder.name).resolve() / "data"
        self.root = data / "library"
        self.enterContext(patch.object(server, "DATA", data))
        self.enterContext(
            patch.object(server, "cfg", server.read(server.DEFAULT_CONFIG))
        )
        self.enterContext(patch.object(server, "lib", None))
        self.enterContext(patch.object(server, "issue", ""))
        self.client = TestClient(
            server.app,
            base_url="http://127.0.0.1:8765",
            headers={"Origin": "http://127.0.0.1:8765", "X-Atlas": "1"},
        )
        self.post("open", create=True)
        f = BytesIO()
        Image.new("RGB", (25, 17), "red").save(f, "PNG")
        self.data = f.getvalue()

    def post(self, route, **data):
        r = self.client.post("/api/" + route, json=data)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def state(self):
        return self.client.get("/api/state").json()

    def upload(self, n=1, *, category=2):
        return self.client.post(
            "/api/import",
            data={"category": str(category)},
            files=[("files", ("Test [x].jpg", self.data, "text/plain"))] * n,
        ).json()

    def test_capture(self):
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()),
            ["design_atlas.db", "images", "trash"],
        )
        self.assertEqual(
            sorted(p.name for p in (self.root / "images").iterdir()),
            ["architecture", "art", "interior-design"],
        )
        self.upload()
        self.upload(10)
        photos = self.state()["images"]
        self.assertEqual(len({p["image_id"] for p in photos}), 11)
        for p in photos:
            self.assertEqual(
                p["path"],
                "images/interior-design/" + str(uuid.UUID(p["image_id"])) + ".png",
            )
            self.assertEqual((self.root / p["path"]).read_bytes(), self.data)
            self.assertEqual(p["palette"], ["#FF0000"])
            self.assertNotIn("original_filename", p)
        self.upload(2)
        self.data = b"not an image"
        self.assertIn("error", self.upload()[0])
        with patch.object(library, "LIMIT", 3):
            self.assertIn("error", self.upload()[0])
        self.assertEqual(len(self.state()["images"]), 13)

    def test_storage_is_locked_to_private_project_data(self):
        self.configure(enabled=False)
        outside = self.root.parent.parent / "outside"
        response = self.client.post(
            "/api/open", json={"path": str(outside), "create": True}
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(outside.exists())
        for path in ("/data/.env", "/data/library/design_atlas.db"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(b"fake-private", response.content)
        with patch.object(server, "DATA", self.root.parent.parent / "linked"):
            server.DATA.symlink_to(self.root.parent, target_is_directory=True)
            self.assertEqual(self.client.post("/api/open", json={}).status_code, 400)
            with self.assertRaises(SystemExit):
                server.load_config()

    def test_import_draft_saves_atomically(self):
        def submit(*contents):
            return self.client.post(
                "/api/import",
                data={
                    "category": "2",
                    "atomic_batch": "true",
                },
                files=[
                    ("files", (f"image-{i}.png", content, "image/png"))
                    for i, content in enumerate(contents, 1)
                ],
            )

        failed = submit(self.data, b"bad image", self.data)
        self.assertEqual(failed.status_code, 400)
        self.assertIn("Image 2:", failed.json()["detail"])
        self.assertEqual(self.state()["images"], [])
        self.assertEqual(list((self.root / "images/interior-design").iterdir()), [])

        saved = submit(*([self.data] * 4))
        self.assertEqual(saved.status_code, 200)
        self.post("open")
        images = self.state()["images"]
        ids = {image["image_id"] for image in images}
        self.assertEqual(ids, {result["id"] for result in saved.json()})
        self.assertEqual(len(ids), 4)

    def test_upgrade_preserves_images_tags_and_legacy_trash(self):
        root = self.root.parent.parent / "legacy" / "library"
        originals = root / "images" / "art"
        originals.mkdir(parents=True)
        trash = root / "trash"
        trash.mkdir()
        stray = trash / "occupied"
        stray.write_text("Unrelated file")
        db_path = root / "design_atlas.db"
        keys = [library.uid(), library.uid()]
        tag_id = library.uid()
        with sqlite3.connect(db_path) as db:
            db.executescript("""
                CREATE TABLE categories(id INTEGER PRIMARY KEY, name TEXT, slug TEXT);
                CREATE TABLE vocabulary(tag_id TEXT PRIMARY KEY, term TEXT,
                    normalized TEXT UNIQUE, chinese TEXT, definition TEXT, kind TEXT,
                    aliases_json TEXT, created_at TEXT);
                CREATE TABLE images(image_id TEXT PRIMARY KEY, category_id INTEGER
                    REFERENCES categories(id), file_ext TEXT, imported_at TEXT, source_url TEXT,
                    palette_json TEXT, analysis_text TEXT, analysis_status TEXT, analysis_error TEXT,
                    upload_id TEXT, upload_order INTEGER, original_filename TEXT, favorite INTEGER,
                    title TEXT, analysis_provider TEXT, analysis_model TEXT, analyzed_at TEXT,
                    deleted_at TEXT, tag_ids_json TEXT);
                CREATE INDEX by_category ON images(category_id);
                INSERT INTO categories VALUES(3, 'Art', 'art');
                PRAGMA user_version=1;
            """)
            db.execute(
                "INSERT INTO vocabulary VALUES(?, 'Warm Minimalism', 'warm minimalism', "
                "'暖极简', 'A legacy tag', 'style', '[]', '2025-01-01')",
                (tag_id,),
            )
            for i, key in enumerate(keys):
                db.execute(
                    "INSERT INTO images VALUES(?,3,'png','2025-01-01','',"
                    "'[\"#FF0000\"]','Existing notes','completed',NULL,'set',?,'image.png',1,"
                    "'Old title','OPENAI','model','2025-01-02',?,?)",
                    (key, i, "2025-01-03" if i else None, json.dumps([tag_id])),
                )
                (originals / (key + ".png")).write_bytes(self.data)

        with self.assertRaises(library.Problem):
            library.Library(root)
        self.assertTrue((originals / (keys[1] + ".png")).is_file())
        with sqlite3.connect(db_path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        stray.unlink()

        migrated = library.Library(root)
        snapshot = migrated.snapshot(tag_id)
        images = {image["image_id"]: image for image in snapshot["images"]}
        self.assertEqual(set(images), set(keys))
        self.assertEqual(snapshot["vocabulary"][0]["term"], "Warm Minimalism")
        self.assertEqual(snapshot["vocabulary"][0]["definition"], "A legacy tag")
        self.assertNotIn("chinese", snapshot["vocabulary"][0])
        self.assertNotIn("aliases", snapshot["vocabulary"][0])
        for i, key in enumerate(keys):
            image = images[key]
            self.assertEqual(image["analysis_text"], "Existing notes")
            self.assertEqual(image["tag_ids"], [tag_id])
            self.assertEqual(image["trashed"], bool(i))
            self.assertEqual(
                image["path"], ("trash/" if i else "images/art/") + key + ".png"
            )
            self.assertEqual((root / image["path"]).read_bytes(), self.data)
        with migrated.transaction() as (db, undo):
            migrated.set_trashed(db, undo, images[keys[1]], False)
            columns = {row[1] for row in db.execute("PRAGMA table_info(images)")}
            self.assertEqual(
                columns,
                {"image_id", "category_id", "file_ext", "imported_at", "source_url",
                 "palette_json", "analysis_text", "analysis_status", "analysis_error"},
            )
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
            fields = {row[1] for row in db.execute("PRAGMA table_info(vocabulary)")}
            self.assertTrue({"chinese", "aliases_json"}.isdisjoint(fields))
        self.assertEqual((originals / (keys[1] + ".png")).read_bytes(), self.data)

    def test_moves(self):
        catalog = self.root / "catalog"
        catalog.mkdir()
        legacy = catalog / "product.md"
        legacy.write_text("# Older catalog")
        self.post("category", name="Web Design")
        self.post("category", id=4, name="Product")
        self.assertTrue((self.root / "images/product").is_dir())
        for name in ["../bad", "ART", "vocabulary", "interior_design"]:
            self.assertGreaterEqual(
                self.client.post("/api/category", json={"name": name}).status_code, 400
            )
        ids = [r["id"] for r in self.upload(4)]
        before = self.state()["images"][-1]
        self.post("edit", ids=ids[:1], category=1, action="move")
        after = self.state()["images"][-1]
        self.assertEqual(
            after,
            before
            | {
                "category_id": 1,
                "slug": "architecture",
                "path": before["path"].replace("interior-design", "architecture"),
            },
        )
        self.assertFalse((self.root / before["path"]).exists())
        self.assertEqual((self.root / after["path"]).read_bytes(), self.data)
        self.assertFalse(list((self.root / "images/product").iterdir()))
        self.post("edit", ids=ids[1:3], category=4, action="move")
        self.assertEqual(len(list((self.root / "images/product").iterdir())), 2)
        self.assertEqual(len(list((self.root / "images/interior-design").iterdir())), 1)
        self.post("open")
        self.assertEqual(list(catalog.iterdir()), [legacy])
        self.assertEqual(legacy.read_text(), "# Older catalog")
        portable_data = self.root.parent.parent / "Portable"
        copy = portable_data / "library"
        shutil.copytree(self.root, copy)
        with patch.object(server, "DATA", portable_data):
            self.post("open")
        self.assertEqual(self.client.get("/api/image/" + ids[0]).content, self.data)
        (copy / after["path"]).unlink()
        with self.assertRaises(library.Problem):
            library.Library(copy)
        (copy / after["path"]).symlink_to(self.root / after["path"])
        self.assertNotEqual(self.client.get("/api/image/" + ids[0]).status_code, 200)
        copy.rename(self.root.parent / "disconnected")
        self.assertFalse(self.state()["opened"])
        self.assertFalse(copy.exists())

    def configure(self, **opts):
        self.post(
            "settings",
            **(
                {
                    "provider": "OPENAI",
                    "key": "fake-private-0001",
                    "enabled": True,
                    "model": "gpt-5-mini",
                }
                | opts
            ),
        )

    def test_analysis(self):
        ids = [r["id"] for r in self.upload(2)]
        self.assertFalse(server.process())
        self.configure()

        with patch.object(
            analysis,
            "request",
            return_value=analysis.Result(analysis="Rhythm", tags=["Minimalism"]),
        ) as mock:
            server.process()
            key = self.state()["vocabulary"][0]["tag_id"]
            self.assertEqual(self.state()["vocabulary"][0]["term"], "Minimalism")
            mock.return_value = analysis.Result(
                analysis="Rhythm", tags=["minimalism", "Minimalism", "Negative Space"]
            )
            server.process()
            self.assertEqual(mock.call_args.kwargs["vocab"], ["Minimalism"])
            self.assertEqual(len(self.state()["images"][0]["tag_ids"]), 2)
        self.assertEqual(len(self.state()["vocabulary"]), 2)
        other = next(
            t["tag_id"] for t in self.state()["vocabulary"] if t["tag_id"] != key
        )
        self.assertEqual(
            [
                p["image_id"]
                for p in self.client.get("/api/state?tag=" + other).json()["images"]
            ],
            [ids[1]],
        )
        self.post("vocabulary", action="rename", id=other, value="Space")
        self.post("vocabulary", action="merge", id=other, value=key, confirm=True)
        for p in self.state()["images"]:
            self.assertEqual(p["tag_ids"], [key])
        self.post("vocabulary", action="delete", id=key, confirm=True)
        self.assertFalse(self.state()["images"][0]["tag_ids"])
        bad = self.upload()[0]["id"]
        with patch.object(
            analysis,
            "request",
            return_value=analysis.Result(
                analysis="Rhythm", tags=["Must roll back", "!!!"]
            ),
        ):
            server.process()
        self.assertFalse(self.state()["vocabulary"])
        self.assertEqual(self.state()["images"][0]["analysis_status"], "failed")
        self.post("edit", action="analyze", ids=[bad])
        with server.lib.transaction() as (db, _):
            db.execute(
                "UPDATE images SET analysis_status='processing' WHERE image_id=?",
                (bad,),
            )
        self.post("open")
        self.assertEqual(self.state()["images"][0]["analysis_status"], "interrupted")
        self.assertFalse(server.process())

    def test_analysis_sends_all_vocabulary_and_reuses_names_across_collections(self):
        self.configure()

        def result(*names):
            return analysis.Result(
                analysis="Notes on visible design cues.",
                tags=list(names),
            )

        with self.assertRaises(ValueError):
            result(*[f"Tag {n}" for n in range(1, 10)])
        art = self.upload(category=3)[0]["id"]
        with patch.object(analysis, "request") as provider:
            provider.return_value = result("Minimalism", "Color Blocking")
            self.assertTrue(server.process())
            self.assertEqual(provider.call_args.kwargs["category"], "Art")
            self.assertEqual(provider.call_args.kwargs["vocab"], [])

            interior = self.upload()[0]["id"]
            provider.return_value = result("minimalism", "Open Plan")
            self.assertTrue(server.process())
            self.assertEqual(provider.call_args.kwargs["category"], "Interior Design")
            self.assertEqual(
                provider.call_args.kwargs["vocab"], ["Color Blocking", "Minimalism"]
            )

            snapshot = self.state()
            vocabulary = {tag["term"]: tag["tag_id"] for tag in snapshot["vocabulary"]}
            self.assertEqual(
                set(vocabulary), {"Minimalism", "Color Blocking", "Open Plan"}
            )
            shared = vocabulary["Minimalism"]
            images = {photo["image_id"]: photo for photo in snapshot["images"]}
            self.assertEqual(
                set(images[art]["tag_ids"]) & set(images[interior]["tag_ids"]),
                {shared},
            )

            self.upload()
            provider.return_value = result("Minimalism")
            self.assertTrue(server.process())
            self.assertEqual(
                provider.call_args.kwargs["vocab"],
                ["Color Blocking", "Minimalism", "Open Plan"],
            )

    def test_settings_and_transport(self):
        self.upload()
        calls = []

        def transport(request):
            calls.append(request.url.host)
            if request.method == "GET":
                return httpx.Response(401)
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "{}"}],
                    "output": [{"content": [{"type": "output_text", "text": "{}"}]}],
                },
            )

        client = httpx.Client
        with patch.object(
            httpx,
            "Client",
            side_effect=lambda **kw: client(
                transport=httpx.MockTransport(transport), **kw
            ),
        ):
            self.configure(enabled=False)
            self.assertFalse(server.process())
            self.assertFalse(calls)
            self.configure(key="fake-private-0002")
            server.cfg = server.load_config()
            self.assertEqual((server.DATA / ".env").stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.state()["providers"]["OPENAI"]["suffix"], "••••0002")
            self.configure(provider="ANTHROPIC", model="claude-haiku-4-5")
            server.process()
            self.assertEqual(self.state()["images"][0]["analysis_status"], "failed")
            self.assertEqual(self.client.post("/api/test").status_code, 400)
            self.assertEqual(calls, ["api.anthropic.com"] * 2)
            self.upload()
            self.configure(key="")
            server.process()
            self.assertEqual(calls[-1], "api.openai.com")
            self.configure(delete=True)
            self.assertFalse(self.state()["ready"])
        self.assertNotIn("fake-private", self.client.get("/api/state").text)
        self.assertNotIn(b"fake-private", (self.root / "design_atlas.db").read_bytes())
        self.assertEqual(
            self.client.post(
                "/api/test", headers={"Origin": "https://other.example"}
            ).status_code,
            403,
        )

    def test_model_discovery(self):
        self.configure(provider="ANTHROPIC", model="claude-haiku-4-5", enabled=False)
        calls = []

        def transport(request):
            calls.append(request.url.path)
            self.assertEqual(request.method, "GET")
            openai = request.url.host == "api.openai.com"
            if openai:
                self.assertEqual(request.headers["Authorization"], "Bearer draft-key-1234")
                if not request.url.params.get("after"):
                    return httpx.Response(200, json={
                        "data": [{"id": "gpt-6-luna"}],
                        "has_more": True,
                        "last_id": "gpt-6-luna",
                    })
                self.assertEqual(request.url.params["after"], "gpt-6-luna")
            else:
                self.assertIn("x-api-key", request.headers)
            return httpx.Response(200, json={
                "data": [{"id": "custom-model", "display_name": "Custom model"}],
                "has_more": False,
            })

        client = httpx.Client
        with patch.object(httpx, "Client", side_effect=lambda **kw: client(
            transport=httpx.MockTransport(transport), **kw
        )):
            models = self.post("models", provider="OPENAI", key="draft-key-1234")["models"]
            self.assertEqual([model["id"] for model in models], ["custom-model", "gpt-6-luna"])
            self.assertEqual(self.post("models", provider="ANTHROPIC")["models"][0]["name"], "Custom model")
        self.assertEqual(calls, ["/v1/models"] * 3)
        self.assertFalse(self.state()["providers"]["OPENAI"]["suffix"])
        self.assertFalse(self.state()["ready"])
        self.assertEqual(self.state()["images"], [])

    def test_pause_keeps_imports_local_until_resume(self):
        self.upload()
        self.configure()
        self.post("analysis-status", enabled=False)
        self.upload()
        with patch.object(analysis, "request", return_value=analysis.Result(
            analysis="Contrast",
            tags=[],
        )) as provider:
            self.assertFalse(server.process())
            provider.assert_not_called()
            self.assertEqual([p["analysis_status"] for p in self.state()["images"]], ["pending"] * 2)
            self.assertEqual(self.state()["providers"]["OPENAI"]["suffix"], "••••0001")
            self.post("analysis-status", enabled=True)
            self.assertTrue(server.process())
            provider.assert_called_once()
            self.assertEqual([p["analysis_status"] for p in self.state()["images"]], ["pending", "completed"])

    def test_trash(self):
        key = self.upload()[0]["id"]
        path = self.root / self.state()["images"][0]["path"]
        trash = self.root / "trash" / path.name
        trash.write_bytes(b"occupied")
        resp = self.client.post("/api/edit", json={"action": "trash", "ids": [key]})
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(path.is_file())
        self.assertFalse(self.state()["images"][0]["trashed"])
        self.assertEqual(trash.read_bytes(), b"occupied")
        trash.unlink()
        for action in ["trash", "restore", "trash"]:
            self.post("edit", action=action, ids=[key])
            trashed = action == "trash"
            self.assertEqual(self.state()["images"][0]["trashed"], trashed)
            self.assertEqual(trash.exists(), trashed)
            self.assertEqual(path.exists(), not trashed)
            self.assertEqual((trash if trashed else path).read_bytes(), self.data)
            self.assertEqual(self.client.get("/api/image/" + key).content, self.data)
            self.post("open")
        self.assertNotEqual(
            self.client.post(
                "/api/edit", json={"ids": [key], "action": "erase"}
            ).status_code,
            200,
        )
        self.post("edit", action="erase", ids=[key], confirm=True)
        self.assertFalse(path.exists())
        self.assertFalse(trash.exists())
        self.assertFalse(self.state()["images"])

    def test_background_resume(self):
        self.upload(2)
        self.configure()
        seen = []

        def reply(settings, **fields):
            seen.append(len(fields["vocab"]))
            return analysis.Result(
                analysis="Contrast",
                tags=["Contrast"],
            )

        with patch.object(analysis, "request", side_effect=reply), self.client:
            for _ in range(100):
                if all(
                    p["analysis_status"] == "completed" for p in self.state()["images"]
                ):
                    break
                time.sleep(0.02)
            self.assertEqual(seen, [0, 1])
            self.assertEqual(len(self.state()["vocabulary"]), 1)
            images = self.state()["images"]
            self.assertTrue(all(p["analysis_text"] == "Contrast" for p in images))
            self.assertTrue(all("title" not in p for p in images))
            self.assertTrue(all(len(p["tag_ids"]) == 1 for p in images))

    def test_on_demand_worker_finishes_current_image_only(self):
        self.assert_current_analysis_finishes(from_dock=False)

    def test_dock_quit_finishes_current_image_only(self):
        self.assert_current_analysis_finishes(from_dock=True)

    def assert_current_analysis_finishes(self, *, from_dock):
        self.upload(2)
        self.configure()
        session = server.BrowserSessions()
        started = threading.Event()
        finish = threading.Event()

        def reply(settings, **fields):
            started.set()
            if not finish.wait(timeout=3):
                raise RuntimeError("Test timed out.")
            return analysis.Result(
                analysis="Contrast",
                tags=[],
            )

        with (
            patch.object(server, "browser_sessions", session),
            patch.object(analysis, "request", side_effect=reply) as provider,
            self.client,
        ):
            self.assertFalse(server.process())
            provider.assert_not_called()
            session.pages = 1
            server.wake.set()
            try:
                self.assertTrue(started.wait(timeout=2))
                if from_dock:
                    session.request_quit()
                    response = self.client.post(
                        "/api/category", json={"name": "Late edit"}
                    )
                    self.assertEqual(response.status_code, 503)
                else:
                    session.pages = 0
            finally:
                finish.set()
            deadline = time.monotonic() + 2
            while server.busy and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(
                sorted(p["analysis_status"] for p in self.state()["images"]),
                ["completed", "pending"],
            )
            provider.assert_called_once()

    def test_formats_and_conflicts(self):
        for fmt, ext in [("JPEG", "jpg"), ("WEBP", "webp")]:
            f = BytesIO()
            Image.new("RGB", (30, 18), "green").save(f, fmt)
            self.data = f.getvalue()
            key = self.upload()[0]["id"]
            self.assertEqual(
                (self.root / "images/interior-design" / f"{key}.{ext}").read_bytes(),
                self.data,
            )
        dst = self.root / "images/art" / f"{key}.webp"
        dst.write_bytes(b"occupied")
        response = self.client.post(
            "/api/edit", json={"action": "move", "ids": [key], "category": 3}
        )
        self.assertNotEqual(response.status_code, 200)
        self.assertEqual(dst.read_bytes(), b"occupied")
        self.assertEqual(self.client.get("/api/image/" + key).content, self.data)

    def test_provider_payloads(self):
        collection = "Lighting Design"
        self.post("category", name=collection)
        category = next(
            c["id"] for c in self.state()["categories"] if c["name"] == collection
        )
        description = (
            "A warm wash of light traces the ceiling edge and makes it read as a separate plane. "
            "Light across the wall reveals the grain of its surface. "
            "A darker background keeps attention on the illuminated foreground."
        )
        names = [
            "Indirect Lighting",
            "Warm Lighting",
            "Wall Washing",
            "Grazing Light",
            "Textured Surfaces",
            "Tonal Contrast",
            "Visual Hierarchy",
            "Layered Lighting",
        ]
        content = json.dumps({"analysis": description, "tags": names})

        def transport(req):
            if req.method == "GET":
                return httpx.Response(200, json={"id": "test"})
            self.assertNotIn(b"fake-private", req.content)
            self.assertNotIn(b"Test [x]", req.content)
            openai = req.url.path == "/v1/responses"
            body = json.loads(req.content)
            parts = body["input" if openai else "messages"][0]["content"]
            prompt = parts[0 if openai else 1]["text"]
            _, context = prompt.rsplit("\nData: ", 1)
            self.assertEqual(
                json.loads(context),
                {
                    "collection": collection,
                    "vocabulary": [] if openai else sorted(names),
                },
            )
            if openai:
                return httpx.Response(
                    200,
                    json={
                        "output": [
                            {"content": [{"type": "output_text", "text": content}]}
                        ]
                    },
                )
            self.assertEqual(req.url.path, "/v1/messages")
            return httpx.Response(
                200, json={"content": [{"type": "text", "text": content}]}
            )

        client = httpx.Client
        with patch.object(
            httpx,
            "Client",
            side_effect=lambda **kw: client(
                transport=httpx.MockTransport(transport), **kw
            ),
        ):
            for provider in ("OPENAI", "ANTHROPIC"):
                self.upload(category=category)
                self.configure(provider=provider, model=server.cfg[provider + "_MODEL"])
                self.post("test")
                server.process()
                self.assertEqual(
                    self.state()["images"][0]["analysis_status"], "completed"
                )
        snapshot = self.state()
        self.assertEqual([tag["term"] for tag in snapshot["vocabulary"]], sorted(names))
        expected_ids = {tag["tag_id"] for tag in snapshot["vocabulary"]}
        for photo in snapshot["images"]:
            self.assertEqual(photo["analysis_text"], description)
            self.assertEqual(set(photo["tag_ids"]), expected_ids)

    def test_qwen_settings_catalog_and_image_analysis(self):
        self.upload()
        model = "qwen3.7-flash"
        key = "sk-mock-qwen-1234"
        self.assertEqual(
            self.state()["providers"]["QWEN"], {"model": model, "suffix": ""}
        )
        calls = []

        def entry(model_id, inputs):
            return {
                "model": model_id,
                "inference_metadata": {
                    "request_modality": inputs,
                    "response_modality": ["Text"],
                },
            }

        def transport(request):
            self.assertEqual(request.url.host, "dashscope-us.aliyuncs.com")
            self.assertEqual(request.headers["Authorization"], "Bearer " + key)
            calls.append(request.method)
            if request.method == "GET":
                self.assertEqual(request.url.path, "/api/v1/models")
                params = request.url.params
                self.assertEqual(params["providers"], "qwen")
                self.assertEqual(params["capabilities"], "VU")
                self.assertEqual(params["features"], "structured-outputs")
                page_no = int(params["page_no"])
                if "model" in params:
                    self.assertEqual(params["model"], model)
                    models, total = [entry(model, ["Image", "Text"])], 1
                elif page_no == 1:
                    models, total = [entry("text-only", ["Text"])], 2
                else:
                    models, total = [entry(model, ["Image", "Text"])], 2
                return httpx.Response(
                    200,
                    json={
                        "success": True,
                        "output": {
                            "page_no": page_no,
                            "page_size": 1,
                            "total": total,
                            "models": models,
                        },
                    },
                )

            self.assertEqual(request.url.path, "/compatible-mode/v1/chat/completions")
            body = json.loads(request.content)
            self.assertEqual(body["model"], model)
            self.assertIs(body["enable_thinking"], False)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            image, prompt = body["messages"][0]["content"]
            self.assertEqual(image["type"], "image_url")
            prefix, encoded = image["image_url"]["url"].split(",", 1)
            self.assertEqual(prefix, "data:image/jpeg;base64")
            with Image.open(BytesIO(base64.b64decode(encoded))) as photo:
                self.assertEqual(photo.size, (25, 17))
            self.assertEqual(
                json.loads(prompt["text"].rsplit("\nData: ", 1)[1]),
                {"collection": "Interior Design", "vocabulary": []},
            )
            result = json.dumps({
                "analysis": "A warm field of color unifies the composition.",
                "tags": ["Color Field"],
            })
            return httpx.Response(
                200, json={"choices": [{"message": {"content": result}}]}
            )

        client = httpx.Client
        with patch.object(
            httpx,
            "Client",
            side_effect=lambda **kw: client(
                transport=httpx.MockTransport(transport), **kw
            ),
        ):
            catalog = self.post("models", provider="QWEN", key=key)
            self.assertEqual(catalog["models"], [{"id": model, "name": model}])
            self.assertFalse(self.state()["providers"]["QWEN"]["suffix"])
            self.configure(provider="QWEN", model=model, key=key, enabled=False)
            self.assertFalse(server.process())
            self.assertEqual(self.state()["providers"]["QWEN"]["suffix"], "••••1234")
            self.post("test")
            self.assertEqual(calls, ["GET", "GET", "GET"])
            self.post("analysis-status", enabled=True)
            self.assertTrue(server.process())
        self.assertEqual(calls[-1], "POST")
        snapshot = self.state()
        self.assertEqual(snapshot["images"][0]["analysis_status"], "completed")
        self.assertEqual(snapshot["vocabulary"][0]["term"], "Color Field")


class DesktopShutdown(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_quit_waits_for_grace_period_and_requests(self):
        with (
            patch.object(server, "monotonic", return_value=100) as clock,
            patch.object(server, "stop", threading.Event()),
            patch.object(server, "wake", threading.Event()),
        ):
            session = server.BrowserSessions()
            session.pages = 1
            session.requests = 1
            session.request_quit()
            waiter = asyncio.create_task(session.wait_until_idle())
            try:
                clock.return_value = 109
                await asyncio.sleep(0.3)
                self.assertFalse(waiter.done())

                clock.return_value = 111
                await asyncio.sleep(0.3)
                self.assertFalse(waiter.done())

                session.requests = 0
                await asyncio.wait_for(waiter, timeout=1)
                self.assertTrue(session.closing.is_set())
            finally:
                waiter.cancel()
                await asyncio.gather(waiter, return_exceptions=True)
