import json
import unittest
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory

from library.core import Library, Passage
from library.extract import decode_text
from library.intelligence import LocalIntelligence
from library.store import SQLiteLibrary


class StubAI:
    def __init__(self):
        self.organize_calls = []
        self.answers = []
        self.failure = None

    def organize(self, title, passages, categories):
        self.organize_calls.append(categories)
        if self.failure:
            raise self.failure
        return {"category": "  Nordic   Design ", "summary": "요약", "tags": ["design"]}

    def answer(self, prompt, sources):
        self.answers.append((prompt, [dict(source) for source in sources]))
        return "[1] 테스트 응답"


class RedesignTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "library.sqlite3"
        self.repo = SQLiteLibrary(self.path)
        self.ai = StubAI()
        self.extractions = 0
        self.library = Library(self.repo, self, LocalIntelligence(), self.ai)

    def read(self, name, content, url):
        self.extractions += 1
        return [Passage("줄 1", content.decode()), Passage("줄 2", "Second passage")]

    def add(self, name, local_only=False):
        item_id, _ = self.library.add(name + ".txt", name.encode(), local_only=local_only)
        self.library.process(item_id)
        return item_id

    def test_tasks_use_only_selected_and_reject_local_material(self):
        selected = self.add("selected")
        local = self.add("local", local_only=True)
        for task in ("key_points", "quiz", "assignment"):
            result = self.library.run_task(task, [selected])
            self.assertEqual(result["sources"][0]["id"], selected)
            self.assertNotIn("model_text", result["sources"][0])
            self.assertIn("Second passage", self.ai.answers[-1][1][0]["model_text"])
        self.assertEqual(len({prompt for prompt, _ in self.ai.answers}), 3)
        for ids in ([], [selected] * 7, [selected, selected], [local]):
            with self.assertRaises(ValueError):
                self.library.run_task("quiz", ids)
        self.assertEqual(len(self.ai.answers), 3)

    def test_direct_request_uses_source_and_asks_for_concrete_next_activity(self):
        selected = self.add("selected")
        self.library.run_task("custom", [selected], "두 사례를 비교해 줘", job_id=uuid4().hex)
        prompt, sources = self.ai.answers[-1]
        self.assertIn("두 사례를 비교해 줘", prompt)
        self.assertIn("## 다음 학습 활동", prompt)
        self.assertIn("어떤 부분", prompt)
        self.assertEqual(sources[0]["id"], selected)
        with self.assertRaisesRegex(ValueError, "요청할 내용"):
            self.library.run_task("custom", [selected], "  ")

    def test_categories_discover_normalize_rename_and_keep_user_override(self):
        first = self.add("first")
        second = self.add("second")
        self.assertIn("Nordic Design", self.ai.organize_calls[-1])
        self.assertEqual(self.library.get(first)["category_id"], self.library.get(second)["category_id"])
        self.library.rename_category("nordic design", "독서 기록")
        self.assertEqual({i["id"] for i in self.library.search(category="독서 기록")}, {first, second})
        self.library.edit(first, {"category": "내 분류"})
        self.library.retry(first)
        self.library.process(first)
        self.assertEqual(self.library.get(first)["category"], "내 분류")
        self.assertEqual(self.library.get(second)["category"], "독서 기록")
        with self.assertRaises(ValueError):
            self.library.rename_category("내 분류", "독서 기록")

    def test_saved_task_is_searchable_and_same_job_does_not_generate_again(self):
        selected = self.add("selected")
        for task in ("key_points", "quiz", "assignment"):
            job_id = uuid4().hex
            result = self.library.run_task(task, [selected], job_id=job_id)
            self.assertEqual(self.library.run_task(task, [selected], job_id=job_id), result)
            restored = SQLiteLibrary(self.path).get(job_id)
            self.assertEqual(restored["task_result"]["answer"], result["answer"])
        self.assertEqual(len(self.ai.answers), 3)
        self.assertEqual(len(self.library.search("테스트 응답", kind="AI 결과")), 3)

    def test_deleting_each_ai_result_keeps_source_and_other_results(self):
        source = self.add("original")
        jobs = []
        for task in ("key_points", "quiz", "assignment", "custom"):
            job = uuid4().hex
            self.library.run_task(task, [source], extra="원문을 설명해 주세요.", job_id=job)
            jobs.append(job)

        for index, job in enumerate(jobs):
            self.library.delete(job)
            self.assertEqual({item["id"] for item in self.library.search(kind="AI 결과")},
                             set(jobs[index + 1:]))
            self.assertEqual(self.library.original(source), b"original")

    def test_empty_upload_reason_and_korean_text_encodings(self):
        item_id, _ = self.library.add("empty.txt", b"", allow_empty=True)
        self.library.process(item_id)
        self.assertIn("0바이트", self.library.get(item_id)["reason"])
        for encoding in ("utf-8", "utf-8-sig", "cp949", "utf-16"):
            self.assertEqual(decode_text("한글 원본\r\n".encode(encoding)), "한글 원본\r\n")

    def test_learning_recommendations_and_review_survive_reopening_database(self):
        material = self.add("12주차 단순 선형 회귀")
        self.assertEqual(self.library.get(material)["recommendation"]["query"], "다중 선형 회귀")
        summary = uuid4().hex
        quiz = uuid4().hex
        self.library.run_task("key_points", [material], job_id=summary)
        self.library.run_task("quiz", [material], job_id=quiz)
        self.assertIn("잔차", self.library.get(summary)["recommendation"]["text"])
        self.assertEqual(self.library.get(quiz)["recommendation"]["state"], "suggested")
        self.library.update_recommendation(quiz, "scheduled", "2026-11-30")
        restored = SQLiteLibrary(self.path)
        self.assertEqual(restored.get(quiz)["recommendation"]["date"], "2026-11-30")
        self.assertEqual(restored.update_recommendation(quiz, "done", "")["state"], "done")

    def test_topic_recommendations_extend_beyond_known_subjects(self):
        material = self.add("해양 생태계 먹이 사슬")
        item = self.library.get(material)
        self.assertEqual(item["recommendation"]["query"], "해양 생태계 먹이 사슬")
        self.assertTrue(item["recommendation"]["date"])
        for activity, expected in (("key_points", "요약을 덮고"), ("assignment", "근거가 약한 주장")):
            result = self.library.run_task(activity, [material], job_id=uuid4().hex)
            rec = self.library.get(result["id"])["recommendation"]
            self.assertIn("해양 생태계", rec["text"])
            self.assertIn(expected, rec["text"])
            self.assertTrue(rec["date"])
        with self.repo.db() as db:
            item.pop("recommendation")
            self.repo._save(db, item)
            db.execute("PRAGMA user_version=1")
        self.assertEqual(SQLiteLibrary(self.path).get(material)["recommendation"]["query"],
                         "해양 생태계 먹이 사슬")

    def test_ai_retry_keeps_content_index_and_skips_extraction(self):
        self.ai.failure = TimeoutError()
        item_id = self.add("searchable")
        item = self.library.get(item_id)
        self.assertEqual((item["status"], item["ai_status"]), ("ready", "unavailable"))
        self.assertIn("초과", item["ai_reason"])
        self.assertTrue(self.library.retry(item_id))
        self.assertFalse(self.library.retry(item_id))
        self.assertEqual(self.library.search("searchable")[0]["id"], item_id)
        self.ai.failure = None
        self.library.process(item_id)
        self.assertEqual(self.extractions, 1)
        self.assertEqual(self.library.get(item_id)["ai_status"], "external")

    def test_existing_sqlite_record_migrates_without_losing_index_or_original(self):
        item_id = self.add("legacy", local_only=True)
        with self.repo.db() as db:
            item = self.repo._row(db, item_id)
            item.pop("category_id")
            item["category"] = "예전 분류"
            db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(item), item_id))
            db.execute("DROP TABLE categories")
            db.execute("PRAGMA user_version=0")
        for _ in range(2):
            repo = SQLiteLibrary(self.path)
            library = Library(repo, self, LocalIntelligence(), self.ai)
            self.assertEqual(library.original(item_id), b"legacy")
            self.assertEqual(library.search("Second")[0]["id"], item_id)
            self.assertIsInstance(library.get(item_id)["category_id"], int)
            self.assertEqual(library.get(item_id)["category"], "예전 분류")

