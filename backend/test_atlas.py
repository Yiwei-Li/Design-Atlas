"""Local-only integration checks. Each test owns a temporary data directory."""

import asyncio
import json
import shutil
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
        self.catalog = self.root / "catalog"

    def post(self, route, **data):
        r = self.client.post("/api/" + route, json=data)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def state(self):
        return self.client.get("/api/state").json()

    def upload(self, n=1, separate=False):
        return self.client.post(
            "/api/import",
            data={"category": "2", "separate": str(separate)},
            files=[("files", ("Test [x].jpg", self.data, "text/plain"))] * n,
        ).json()

    def test_capture(self):
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()),
            ["catalog", "design_atlas.db", "images"],
        )
        self.assertEqual(
            sorted(p.name for p in self.catalog.iterdir()),
            ["architecture.md", "art.md", "interior-design.md", "vocabulary.md"],
        )
        self.assertEqual(
            sorted(p.name for p in (self.root / "images").iterdir()),
            ["architecture", "art", "interior-design"],
        )
        self.upload()
        self.upload(10)
        photos = self.state()["images"]
        self.assertEqual(len({p["upload_id"] for p in photos[:10]}), 1)
        self.assertEqual({p["upload_order"] for p in photos[:10]}, set(range(10)))
        self.assertEqual(len({p["image_id"] for p in photos}), 11)
        for p in photos:
            self.assertEqual(
                p["path"],
                "images/interior-design/" + str(uuid.UUID(p["image_id"])) + ".png",
            )
            self.assertEqual((self.root / p["path"]).read_bytes(), self.data)
            self.assertEqual(p["palette"], ["#FF0000"])
        self.upload(2, True)
        self.assertNotEqual(*[p["upload_id"] for p in self.state()["images"][:2]])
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

    def test_moves(self):
        self.post("category", name="Web Design")
        self.assertTrue((self.catalog / "web-design.md").exists())
        self.post("category", id=4, name="Product")
        self.assertFalse((self.catalog / "web-design.md").exists())
        self.assertTrue((self.root / "images/product").is_dir())
        for name in ["../bad", "ART", "vocabulary", "interior_design"]:
            self.assertGreaterEqual(
                self.client.post("/api/category", json={"name": name}).status_code, 400
            )
        ids = [r["id"] for r in self.upload(4)]
        self.post("edit", ids=ids, action="favorite")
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
        self.assertIn(ids[0], (self.catalog / "architecture.md").read_text())
        self.assertNotIn(ids[0], (self.catalog / "interior-design.md").read_text())
        self.assertFalse(list((self.root / "images/product").iterdir()))
        self.post("edit", ids=ids[1:3], category=4, action="move")
        self.assertEqual(len(list((self.root / "images/product").iterdir())), 2)
        self.assertEqual(len(list((self.root / "images/interior-design").iterdir())), 1)
        shutil.rmtree(self.catalog)
        self.post("open")
        self.assertTrue((self.catalog / "product.md").exists())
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

        def term(name, aliases=None):
            if aliases is None:
                aliases = []
            return {
                "term": name,
                "chinese": "设计",
                "definition": "Form 形",
                "kind": "form",
                "aliases": aliases,
            }

        def result(ids, terms):
            return analysis.Result(
                title="Red 红",
                analysis="Rhythm 节奏",
                existing_tag_ids=ids,
                proposed_new_tags=terms,
            )

        with patch.object(
            analysis,
            "request",
            return_value=result([], [term("Warm Minimalism", ["Warm Minimalist"])]),
        ) as mock:
            server.process()
            key = self.state()["vocabulary"][0]["tag_id"]
            mock.return_value = result(
                [key], [term("Warm-minimalist"), term("Negative Space")]
            )
            server.process()
            self.assertEqual(mock.call_args.kwargs["vocab"][0]["tag_id"], key)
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
            return_value=result(["missing"], [term("Must roll back")]),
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
        for route in ("state", "export"):
            self.assertNotIn("fake-private", self.client.get("/api/" + route).text)
        self.assertNotIn(b"fake-private", (self.root / "design_atlas.db").read_bytes())
        self.assertEqual(
            self.client.post(
                "/api/test", headers={"Origin": "https://other.example"}
            ).status_code,
            403,
        )

    def test_trash(self):
        key = self.upload()[0]["id"]
        path = self.root / self.state()["images"][0]["path"]
        for action in ["trash", "restore", "trash"]:
            self.post("edit", action=action, ids=[key])
            self.assertEqual(
                key in (self.catalog / "interior-design.md").read_text(),
                action == "restore",
            )
            self.assertTrue(path.exists())
        self.assertNotEqual(
            self.client.post(
                "/api/edit", json={"ids": [key], "action": "erase"}
            ).status_code,
            200,
        )
        self.post("edit", action="erase", ids=[key], confirm=True)
        self.assertFalse(path.exists())
        self.assertFalse(self.state()["images"])

    def test_background_resume(self):
        self.upload(2)
        self.configure()
        seen = []

        def reply(settings, **fields):
            seen.append(len(fields["vocab"]))
            return analysis.Result(
                title="Red 红",
                analysis="Contrast 对比",
                existing_tag_ids=[],
                proposed_new_tags=[
                    analysis.Term(
                        term="Contrast",
                        chinese="对比",
                        definition="Difference 差异",
                        kind="color",
                    )
                ],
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
            self.assertIn("Contrast", (self.catalog / "interior-design.md").read_text())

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
                title="Red",
                analysis="Contrast",
                existing_tag_ids=[],
                proposed_new_tags=[],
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
        content = json.dumps(
            {
                "title": "Red 红",
                "analysis": "Warm red 暖红",
                "existing_tag_ids": [],
                "proposed_new_tags": [],
            }
        )

        def transport(req):
            if req.method == "GET":
                return httpx.Response(200, json={"id": "test"})
            self.assertNotIn(b"fake-private", req.content)
            self.assertNotIn(b"Test [x]", req.content)
            self.assertIn(b"#FF0000", req.content)
            if req.url.path == "/v1/responses":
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
                self.upload()
                self.configure(provider=provider, model=server.cfg[provider + "_MODEL"])
                self.post("test")
                server.process()
                self.assertEqual(
                    self.state()["images"][0]["analysis_provider"], provider
                )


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
