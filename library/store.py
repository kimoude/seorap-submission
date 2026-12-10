from contextlib import contextmanager
import json
import re
import sqlite3

from .core import NotFound
from .learning import recommend
from datetime import date

WORDS = re.compile(r"[가-힣a-zA-Z0-9]+")
EDITABLE = {"title", "category", "tags", "note"}
SYNONYMS = (
    {"프로모션", "할인", "이벤트", "행사"}, {"리뉴얼", "리브랜딩", "개편"},
    {"예산", "비용", "지출", "경비"}, {"강의", "수업", "교과"},
    {"회의", "미팅", "회의록"}, {"과제", "숙제", "레포트", "보고서"},
)


class SQLiteLibrary:
    def __init__(self, path):
        self.path = path
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
                    data TEXT NOT NULL, original BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS passages (
                    item_id TEXT NOT NULL, number INTEGER NOT NULL, location TEXT NOT NULL, text TEXT NOT NULL,
                    PRIMARY KEY (item_id, number)
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS indexed USING fts5(
                    item_id UNINDEXED, title, text, tokenize='trigram'
                );
            """)

            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, normalized TEXT NOT NULL UNIQUE
            )""")
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                for row in db.execute("SELECT data FROM items").fetchall():
                    item = json.loads(row["data"])
                    self._assign_category(db, item)
                    item["edited"] = sorted(set(item["edited"]) | {"category"})
                    self._save(db, item)
                    self._index(db, item)
                db.execute("PRAGMA user_version=1")
            if db.execute("PRAGMA user_version").fetchone()[0] < 2:
                for row in db.execute("SELECT data FROM items WHERE json_extract(data, '$.status') = 'ready'"):
                    item = json.loads(row["data"])
                    current = item.get("recommendation")
                    if current:
                        if current["kind"] == "topic" and "date" not in current:
                            task_result = item.get("task_result") or {}
                            updated = recommend(item, task_result.get("task"), task_result.get("sources", []))
                            if updated:
                                current["date"] = updated["date"]
                                self._save(db, item)
                        continue
                    task_result = item.get("task_result") or {}
                    item["recommendation"] = recommend(item, task_result.get("task"), task_result.get("sources", []))
                    self._save(db, item)
                db.execute("PRAGMA user_version=2")

    @staticmethod
    def _category_name(value):
        if not isinstance(value, str):
            raise ValueError("카테고리 이름을 입력하세요.")
        name = " ".join(value.split())
        if not 1 <= len(name) <= 60:
            raise ValueError("카테고리 이름은 1~60자로 입력하세요.")
        return name

    def _assign_category(self, db, item):
        name = self._category_name(item["category"])
        db.execute("INSERT OR IGNORE INTO categories(name, normalized) VALUES (?, ?)", (name, name.casefold()))
        row = db.execute("SELECT id, name FROM categories WHERE normalized=?", (name.casefold(),)).fetchone()
        item.update(category_id=row["id"], category=row["name"])

    def category_names(self):
        with self.db() as db:
            return [row[0] for row in db.execute("""
                SELECT name FROM categories WHERE id IN (
                    SELECT DISTINCT json_extract(data, '$.category_id') FROM items
                ) AND name != '미분류' ORDER BY name
            """)]

    def rename_category(self, current, replacement):
        current = self._category_name(current)
        name = self._category_name(replacement)
        if "미분류" in (current, name):
            raise ValueError("미분류는 기본 분류로 유지됩니다.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM categories WHERE normalized=?", (current.casefold(),)).fetchone()
            if row is None:
                raise ValueError("카테고리를 찾지 못했습니다.")
            category_id = row["id"]
            try:
                db.execute("UPDATE categories SET name=?, normalized=? WHERE id=?", (name, name.casefold(), category_id))
            except sqlite3.IntegrityError:
                raise ValueError("같은 이름의 카테고리가 이미 있습니다.") from None
            rows = db.execute("SELECT data FROM items WHERE json_extract(data, '$.category_id')=?", (category_id,))
            for entry in rows.fetchall():
                item = json.loads(entry["data"])
                item["category"] = name
                item["edited"] = sorted(set(item["edited"]) | {"category"})
                self._save(db, item)
                self._index(db, item)
        return name

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _row(db, item_id):
        row = db.execute("SELECT data FROM items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            raise NotFound(item_id)
        return json.loads(row["data"])

    def insert(self, item, content):
        item.update(status="pending", phase="queued", generation=0, category="미분류", tags=[], note=item.get("note", ""), summary="",
                    reason="", ai_status="pending", edited=[], versions=[])
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._assign_category(db, item)
            inserted = db.execute("INSERT OR IGNORE INTO items VALUES (?, ?, ?, ?)",
                                  (item["id"], item["digest"], json.dumps(item), content)).rowcount
            row = db.execute("SELECT id FROM items WHERE digest=?", (item["digest"],)).fetchone()
            return row["id"], bool(inserted)

    def save_task(self, item, content, passages):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM items WHERE id=?", (item["id"],)).fetchone():
                return
            self._assign_category(db, item)
            db.execute("INSERT INTO items VALUES (?, ?, ?, ?)",
                       (item["id"], item["digest"], json.dumps(item), content))
            db.executemany("INSERT INTO passages VALUES (?, ?, ?, ?)",
                           [(item["id"], n, p.location, p.text) for n, p in enumerate(passages)])
            self._index(db, item)

    def pending(self):
        with self.db() as db:
            return [row[0] for row in db.execute(
                "SELECT id FROM items WHERE json_extract(data,'$.status')='pending' OR json_extract(data,'$.ai_status')='pending'")]

    def get(self, item_id):
        with self.db() as db:
            item = self._row(db, item_id)
            item["passages"] = [dict(row) for row in db.execute(
                "SELECT number,location,text FROM passages WHERE item_id=? ORDER BY number", (item_id,))]
            return item

    def original(self, item_id):
        with self.db() as db:
            row = db.execute("SELECT original FROM items WHERE id=?", (item_id,)).fetchone()
            if row is None:
                raise NotFound(item_id)
            return row[0]

    @staticmethod
    def _save(db, item):
        db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(item), item["id"]))

    @staticmethod
    def _index(db, item):
        item_id = item["id"]
        db.execute("DELETE FROM indexed WHERE item_id=?", (item_id,))
        title = " ".join([item["title"], item["name"], item["category"], *item["tags"]])
        db.execute("INSERT INTO indexed VALUES (?, ?, ?)", (item_id, title, item["note"] + " " + item["url"]))
        db.execute("INSERT INTO indexed SELECT item_id, ?, text FROM passages WHERE item_id=?", (title, item_id))

    def finish(self, item_id, passages, fields, *, generation=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._row(db, item_id)
            if generation is not None and item.get("generation", 0) != generation:
                return False
            if item["local_only"] and fields.get("ai_status") == "pending":
                fields = {**fields, "ai_status": "local"}
            item.update({key: value for key, value in fields.items() if key not in item["edited"]})
            if item["status"] == "ready" and "recommendation" not in item:
                item["recommendation"] = recommend(item)
            self._assign_category(db, item)
            db.execute("DELETE FROM passages WHERE item_id=?", (item_id,))
            db.executemany("INSERT INTO passages VALUES (?, ?, ?, ?)",
                           [(item_id, n, p.location, p.text) for n, p in enumerate(passages)])
            self._save(db, item)
            self._index(db, item)
            return True

    def update(self, item_id, fields, *, generation=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._row(db, item_id)
            if generation is not None and item.get("generation", 0) != generation:
                return False
            if "category" in fields:
                fields = {**fields, "category": self._category_name(fields["category"])}
            if fields.get("local_only") is True and item["ai_status"] == "pending" and item["status"] == "ready":
                item.update(ai_status="local", ai_reason="", generation=item.get("generation", 0) + 1)
            changes = {key for key in EDITABLE.intersection(fields) if item[key] != fields[key]}
            if changes:
                item["versions"] = [*item["versions"][-19:], {key: item[key] for key in EDITABLE}]
                item["edited"] = sorted(set(item["edited"]) | changes)
            if item.get("authored") and "note" in changes and item["note"] != fields["note"]:
                db.execute("DELETE FROM passages WHERE item_id=?", (item_id,))
                item.update(status="pending", phase="queued", ai_status="pending", summary="", reason="",
                            generation=item.get("generation", 0) + 1)
            item.update(fields)
            if "category" in fields:
                self._assign_category(db, item)
            self._save(db, item)
            if changes:
                self._index(db, item)
            return True

    def retry(self, item_id):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._row(db, item_id)
            if item["status"] == "pending" or item["ai_status"] == "pending":
                return False
            if item["status"] == "ready" and item["ai_status"] == "unavailable":
                item.update(ai_status="local" if item["local_only"] else "pending", ai_reason="")
            else:
                item.update(status="pending", phase="queued", ai_status="pending", reason="", ai_reason="")
            item["generation"] = item.get("generation", 0) + 1
            self._save(db, item)
            return True

    def update_recommendation(self, item_id, state, due):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._row(db, item_id)
            recommendation = item.get("recommendation")
            if not recommendation or recommendation["kind"] != "review":
                raise NotFound(item_id)
            if state == "scheduled":
                due = date.fromisoformat(due).isoformat()
                recommendation["date"] = due
            elif state not in ("done", "hidden"):
                raise ValueError("복습 상태를 확인하세요.")
            recommendation["state"] = state
            self._save(db, item)
            return recommendation

    def delete(self, item_id):
        with self.db() as db:
            self._row(db, item_id)
            for table in ("indexed", "passages"):
                db.execute(f"DELETE FROM {table} WHERE item_id=?", (item_id,))
            db.execute("DELETE FROM items WHERE id=?", (item_id,))

    def search(self, query, category, kind, after, before, recent):
        terms = set(WORDS.findall(query.casefold()))
        expansions = set().union(*(group for group in SYNONYMS if terms & group)) - terms
        weights = {**dict.fromkeys(expansions, 1), **dict.fromkeys(terms, 3)}
        hits = []
        with self.db() as db:
            candidate_ids = set()
            for term in weights:
                if len(term) >= 3:
                    candidate_ids.update(row[0] for row in db.execute(
                        "SELECT DISTINCT item_id FROM indexed WHERE indexed MATCH ?", (f'"{term}"',)))
            for row in db.execute("SELECT data FROM items ORDER BY json_extract(data,'$.created') DESC"):
                item = json.loads(row["data"])
                date = item["created"][:10]
                if (category and item["category"] != category or kind and item["kind"] != kind
                        or after and date < after or before and date >= before):
                    continue
                item.pop("versions", None)
                combined = " ".join([item["title"], item["name"], item["category"], *item["tags"], item["note"], item["url"]]).casefold()
                matched = {term for term in terms if term in combined}
                score = sum(weight * 2 for term, weight in weights.items() if term in combined)
                excerpt = None
                if weights and (item["id"] in candidate_ids or any(len(term) < 3 for term in weights)):
                    best = 0
                    for passage in db.execute("SELECT number,location,text FROM passages WHERE item_id=?", (item["id"],)):
                        text = passage["text"].casefold()
                        matched.update(term for term in terms if term in text)
                        rank = sum(weight for term, weight in weights.items() if term in text)
                        if rank > best:
                            best, excerpt = rank, dict(passage)
                    score += best
                if weights and not score:
                    continue
                item["excerpt"] = excerpt["text"] if excerpt else ""
                item["location"] = excerpt["location"] if excerpt else ""
                item["passage"] = excerpt["number"] if excerpt else None
                item["matched_terms"] = sorted(matched)
                hits.append((len(matched), score, item))
        if recent:
            hits.sort(key=lambda hit: (hit[0], hit[2]["created"][:7], hit[1]), reverse=True)
        else:
            hits.sort(key=lambda hit: hit[:2], reverse=True)
        return [item for _, _, item in hits]

