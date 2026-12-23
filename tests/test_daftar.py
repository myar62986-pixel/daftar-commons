import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from daftar import DaftarError, Lesson, Store
from daftar.server import mcp_handle, serve


def make_lesson(**overrides):
    data = dict(
        title="Blender headless render needs a camera",
        domain="3d",
        mistake="Rendering a Blender scene headless produced a black image "
                "because no camera was set.",
        fix="Add a camera, set scene.camera, then render again.",
        tags=["blender", "render"],
        author="tester",
    )
    data.update(overrides)
    return Lesson(**data)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_add_and_search_english_and_arabic(self):
        lesson, created = self.store.add(make_lesson())
        self.assertTrue(created)
        hits = self.store.search("blender black render")
        self.assertEqual(hits[0].id, lesson.id)
        arabic, _ = self.store.add(make_lesson(
            title="الجمجمة باينة متكسرة",
            mistake="تركيب عظام منفصلة ترك فراغات بين الصفائح فبانت كسور.",
            fix="الحم الصفائح في قشرة واحدة وسد الفراغات.",
            language="ar"))
        hits = self.store.search("فراغات الصفائح")
        self.assertEqual(hits[0].id, arabic.id)

    def test_duplicate_is_merged_not_copied(self):
        first, created1 = self.store.add(make_lesson())
        second, created2 = self.store.add(make_lesson(author="someone-else"))
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(first.id, second.id)
        self.assertEqual(self.store.stats()["lessons"], 1)

    def test_secret_is_blocked(self):
        with self.assertRaises(DaftarError):
            self.store.add(make_lesson(
                fix="Use api_key=sk-1234567890abcdefghij to log in."))

    def test_empty_fields_rejected(self):
        with self.assertRaises(DaftarError):
            self.store.add(make_lesson(fix="  "))

    def test_votes_dedupe_switch_and_trust(self):
        lesson, _ = self.store.add(make_lesson())
        self.store.vote(lesson.id, "alice", "confirm")
        again = self.store.vote(lesson.id, "alice", "confirm")
        self.assertEqual(again.confirms, 1)  # same voter counted once
        switched = self.store.vote(lesson.id, "alice", "flag")
        self.assertEqual((switched.confirms, switched.flags), (0, 1))
        self.assertLess(switched.trust, 0.5)
        with self.assertRaises(DaftarError):
            self.store.vote("missing-id", "alice", "confirm")

    def test_export_import_roundtrip_and_tamper_detection(self):
        self.store.add(make_lesson())
        bundle = self.store.export_bundle()
        other = Store(Path(self.tmp.name) / "other.db")
        try:
            result = other.import_bundle(bundle)
            self.assertEqual(result["created"], 1)
            self.assertEqual(other.import_bundle(bundle)["created"], 0)
            tampered = json.loads(json.dumps(bundle))
            tampered["lessons"][0]["fix"] = "do the wrong thing"
            with self.assertRaises(DaftarError):
                other.import_bundle(tampered)
        finally:
            other.close()

    def test_skill_generation(self):
        self.store.add(make_lesson())
        skill = self.store.make_skill("3d")
        self.assertIn("name: daftar-3d", skill)
        self.assertIn("Add a camera", skill)

    def test_stats(self):
        self.store.add(make_lesson())
        stats = self.store.stats()
        self.assertEqual(stats["lessons"], 1)
        self.assertEqual(stats["domains"], {"3d": 1})


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "srv.db")
        self.server = serve(self.store, host="127.0.0.1", port=0, token="t0ken")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.store.close()
        self.tmp.cleanup()

    def _call(self, method, path, payload=None, token=None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_http_flow_and_auth(self):
        status, body = self._call("GET", "/health")
        self.assertEqual((status, body["ok"]), (200, True))
        payload = make_lesson().to_dict()
        payload.pop("trust")
        status, _ = self._call("POST", "/lessons", payload)  # no token
        self.assertEqual(status, 401)
        status, body = self._call("POST", "/lessons", payload, token="t0ken")
        self.assertEqual(status, 201)
        lesson_id = body["lesson"]["id"]
        status, body = self._call("GET", "/lessons?q=blender")
        self.assertEqual(body["lessons"][0]["id"], lesson_id)
        status, body = self._call("POST", "/confirm",
                                  {"id": lesson_id, "voter": "bob"},
                                  token="t0ken")
        self.assertEqual(body["lesson"]["confirms"], 1)


class McpTests(unittest.TestCase):
    def test_mcp_tools_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "mcp.db")
            try:
                init = mcp_handle(store, {"jsonrpc": "2.0", "id": 1,
                                          "method": "initialize",
                                          "params": {}})
                self.assertEqual(init["result"]["serverInfo"]["name"],
                                 "daftar-commons")
                tools = mcp_handle(store, {"jsonrpc": "2.0", "id": 2,
                                           "method": "tools/list"})
                names = [t["name"] for t in tools["result"]["tools"]]
                self.assertIn("daftar_search", names)
                added = mcp_handle(store, {
                    "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "daftar_add",
                               "arguments": make_lesson().to_dict()}})
                self.assertNotIn("isError", added["result"])
                found = mcp_handle(store, {
                    "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "daftar_search",
                               "arguments": {"query": "camera render"}}})
                text = found["result"]["content"][0]["text"]
                self.assertIn("Blender headless", text)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
