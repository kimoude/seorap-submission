from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from library.core import Library, Passage
from library.intelligence import LocalIntelligence
from library.store import SQLiteLibrary


class ProcessingTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = SQLiteLibrary(Path(folder.name) / "test.sqlite3")
        self.library = Library(self.repo, self, LocalIntelligence())

    def read(self, name, content, url):
        return [Passage("줄 1", content.decode())] if content else []

    def test_edit_and_restore_while_extraction_is_in_flight(self):
        item_id, _ = self.library.add("메모.txt", "원래내용".encode(), authored=True)
        read = self.read

        def change_then_restore(*args):
            self.library.edit(item_id, {"note": "수정내용"})
            self.library.restore(item_id, 0)
            return read(*args)

        self.read = change_then_restore
        self.library.process(item_id)
        item = self.library.get(item_id)
        self.assertEqual((item["status"], item["phase"]), ("pending", "queued"))
        self.assertEqual(item["passages"], [])
        self.read = read
        self.library.process(item_id)
        self.assertEqual(self.library.get(item_id)["status"], "ready")

    def test_duplicate_retry_and_legacy_record(self):
        item_id, _ = self.library.add("legacy.txt", b"hello")
        self.library.process(item_id)
        with self.repo.db() as db:
            data = self.repo._row(db, item_id)
            del data["generation"]
            db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(data), item_id))
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(self.library.retry, [item_id] * 4))
        self.assertEqual(replies.count(True), 1)
        self.library.process(item_id)
        self.assertEqual(self.library.get(item_id)["status"], "ready")

    def test_empty_authored_memo_does_not_replace_existing_body(self):
        item_id, _ = self.library.add("메모.txt", "기록".encode(), authored=True)
        with self.assertRaises(ValueError):
            self.library.edit(item_id, {"note": "   "})
        self.assertEqual(self.repo.get(item_id)["note"], "기록")

    def test_stale_work_does_not_send_old_memo_to_external_ai(self):
        class External:
            def organize(self, title, passages, categories):
                raise AssertionError("Stale content must not reach external AI")

        self.library = Library(self.repo, self, LocalIntelligence(), External())
        item_id, _ = self.library.add("메모.txt", "이전본문".encode(), local_only=False, authored=True)
        read = self.read

        def edit_during_extraction(*args):
            self.library.edit(item_id, {"note": "최신본문"})
            return read(*args)

        self.read = edit_during_extraction
        self.library.process(item_id)
        self.assertEqual(self.library.get(item_id)["phase"], "queued")


    def test_markdown_roundtrip_survives_repository_reopen(self):
        from library.extract import Documents

        raw = "# 수업메모\n고래포스터를 준비한다.".encode()
        library = Library(self.repo, Documents(), LocalIntelligence())
        item_id, _ = library.add("수업.md", raw)
        library.process(item_id)
        backup = self.repo.path.with_name("restored.sqlite3")
        with closing(sqlite3.connect(self.repo.path)) as source, closing(sqlite3.connect(backup)) as target:
            source.backup(target)
        reopened = Library(SQLiteLibrary(backup), Documents(), LocalIntelligence())
        self.assertEqual(reopened.original(item_id), raw)
        self.assertEqual(reopened.search("고래포스터")[0]["id"], item_id)

    def test_failed_extraction_can_recover_without_reupload(self):
        item_id, _ = self.library.add("sample.txt", b"recoverable content")
        read = self.read

        def fail(*args):
            raise OSError("temporary read error")

        self.read = fail
        self.library.process(item_id)
        self.assertEqual(self.library.get(item_id)["status"], "metadata")
        self.assertEqual(self.library.original(item_id), b"recoverable content")
        self.read = read
        self.assertTrue(self.library.retry(item_id))
        self.library.process(item_id)
        self.assertEqual(self.library.search("recoverable")[0]["id"], item_id)
