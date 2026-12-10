import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer
from zipfile import ZipFile

from library.core import Library
from library.extract import Documents
from library.http import handler
from library.intelligence import LocalIntelligence
from library.store import SQLiteLibrary


class PrototypeTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name, "test.sqlite3")
        self.repo = SQLiteLibrary(self.path)
        self.library = Library(self.repo, Documents(), LocalIntelligence())

    def test_save_process_and_find_by_content(self):
        original = "학교 동아리\n예산 55000\n할인 행사 포스터".encode()
        item, created = self.library.add("자료.txt", original)
        self.assertTrue(created)
        self.assertEqual(self.library.add("복사본.txt", original), (item, False))
        self.assertEqual(SQLiteLibrary(self.path).pending(), [item])
        self.library.process(item)
        match, = self.library.search("지난번에 받은 프로모션 찾아줘")
        self.assertEqual(match["id"], item)
        self.assertEqual(match["location"], "줄 3")
        self.assertEqual(self.library.search("55")[0]["id"], item)
        self.assertEqual(self.library.search("55000", category="학교")[0]["id"], item)
        self.assertEqual(self.repo.original(item), original)
        summary = self.library.answer("프로모션", [item])
        self.assertIn("할인 행사", summary["answer"])
        self.assertEqual(summary["sources"][0]["number"], 2)

    def test_manual_fields_survive_retry_and_delete(self):
        item, _ = self.library.add("업무.txt", "회사 회의".encode())
        self.library.process(item)
        self.repo.update(item, {"category": "내 분류", "note": "예약일"})
        self.repo.retry(item)
        self.library.process(item)
        self.assertEqual(self.repo.get(item)["category"], "내 분류")
        self.assertEqual(self.library.search("예약일")[0]["id"], item)
        self.assertEqual(self.repo.get(item)["versions"][0]["category"], "회사")
        self.repo.delete(item)
        self.assertEqual(self.library.search("회사"), [])

    def test_office_and_unreadable_files(self):
        office = BytesIO()
        with ZipFile(office, "w") as archive:
            archive.writestr("word/document.xml", '<w:document xmlns:w="urn:test"><w:p><w:r><w:t>학교 과제 제출</w:t></w:r></w:p></w:document>')
        good, _ = self.library.add("제출물.docx", office.getvalue())
        bad, _ = self.library.add("손상.docx", b"bad")
        self.library.process(good)
        self.library.process(bad)
        self.assertEqual(self.library.search("과제")[0]["id"], good)
        self.assertEqual(self.repo.get(bad)["status"], "metadata")
        self.assertEqual(self.repo.original(bad), b"bad")

    def test_external_is_opt_in(self):
        class External:
            def organize(self, title, passages, categories):
                raise AssertionError("외부에 전달되면 안 됩니다")
        library = Library(self.repo, Documents(), LocalIntelligence(), External())
        item, _ = library.add("암기.txt", "암기 데이터".encode())
        library.process(item)
        with self.assertRaises(ValueError):
            library.answer("암기", [item], use_external=True)

    def test_http_roundtrip(self):
        static = Path(__file__).resolve().parents[1] / "web"
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.library, static))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with urlopen(base + "/") as page:
            self.assertIn("자료 지도", page.read().decode())
        with self.assertRaises(HTTPError) as failure:
            urlopen(Request(base + "/api/demo", method="POST"))
        self.assertEqual(failure.exception.code, 403)
        with urlopen(Request(base + "/api/files?name=test.txt", data=b"budget 42000",
                             headers={"X-Library-Request": "1"})) as response:
            self.assertEqual(response.status, 202)
            item = json.load(response)["id"]
        self.library.process(item)
        with urlopen(base + "/api/items?q=42000") as response:
            self.assertEqual(json.load(response)[0]["id"], item)
        with urlopen(base + f"/api/items/{item}/original") as response:
            self.assertEqual(response.read(), b"budget 42000")
        for suffix in ("txt", "md", "csv", "tsv"):
            content = f"한글 {suffix}\r\n".encode("cp949")
            with urlopen(Request(base + f"/api/files?name=korean.{suffix}", data=content,
                                 headers={"X-Library-Request": "1"})) as response:
                item_id = json.load(response)["id"]
            with urlopen(base + f"/api/items/{item_id}/original") as response:
                self.assertEqual(response.headers.get_content_charset(), "utf-8")
                self.assertEqual(response.read().decode(), f"한글 {suffix}\r\n")
            with urlopen(base + f"/api/items/{item_id}/download") as response:
                self.assertTrue(response.headers["Content-Disposition"].startswith("attachment"))
                self.assertEqual(response.read(), content)
        with urlopen(Request(base + "/api/files?name=empty.txt", data=b"",
                             headers={"X-Library-Request": "1"})) as response:
            empty_id = json.load(response)["id"]
        self.library.process(empty_id)
        self.assertIn("0바이트", self.library.get(empty_id)["reason"])

    def test_remote_listener_checks_identity_origin_and_keeps_oauth_local(self):
        origin = "https://drawer.example.ts.net"
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(
            self.library, Path(__file__).resolve().parents[1] / "web",
            remote_origin=origin, remote_user="owner@example.com"))
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        trusted = {"Host": "drawer.example.ts.net", "Tailscale-User-Login": "owner@example.com"}
        write_headers = dict(trusted, Origin=origin, **{"X-Library-Request": "1"})
        for path, headers, data in [
            ("/", {"Host": trusted["Host"]}, None),
            ("/api/items", dict(trusted, Host="127.0.0.1"), None),
            ("/api/items", dict(trusted, **{"Tailscale-User-Login": "guest@example.com"}), None),
            ("/api/files?name=test.txt", dict(write_headers, Origin="https://other.example"), b"test"),
            ("/auth/callback", trusted, None),
            ("/api/ai/logout", write_headers, b"{}"),
            ("/api/ai/alternate/logout", write_headers, b"{}"),
        ]:
            with self.assertRaises(HTTPError) as failure:
                urlopen(Request(base + path, headers=headers, data=data))
            self.assertEqual(failure.exception.code, 403)
        with urlopen(Request(base + "/api/files?name=remote.txt", headers=write_headers,
                             data=b"remote material")) as response:
            item_id = json.load(response)["id"]
        with urlopen(Request(base + f"/api/items/{item_id}/download", headers=trusted)) as response:
            self.assertEqual(response.read(), b"remote material")


if __name__ == "__main__":
    unittest.main()

