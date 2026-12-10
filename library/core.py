from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import PurePath
import re
from urllib.error import HTTPError, URLError
from typing import Protocol
from .learning import recommend
from sqlite3 import Error as StorageError
from uuid import uuid4


AI_TASKS = {
    "key_points": "핵심 주장, 주요 사실, 결론을 요약해 주세요.",
    "quiz": "복습 문제를 만들고 정답과 해설을 별도 구역에 적어 주세요.",
    "assignment": "자료에 나온 개념과 사례로 과제를 어떻게 진행할지 단계별로 설명하세요. 각 단계에서 무엇을 작성하고, 어떤 근거를 인용하며, 무엇을 비교할지 구체적으로 제시하세요.",
    "custom": "사용자의 직접 요청을 선택한 자료에 적용하세요.",
}

NEXT_ACTIVITY = (
    "답변 끝에 '## 다음 학습 활동'을 추가하세요. 앞에서 실제로 설명한 고유 개념, 공식, 사례나 오류를 하나 골라 "
    "왜 다음에 다뤄야 하는지, 어느 자료 [번호]의 어떤 부분을 기준으로 무엇을 하고, "
    "무엇을 설명하거나 만들어야 완료인지, 언제 복습할지 적으세요. 과제라면 우선 검토할 주장·조건·근거를 명시하세요. "
    "자료가 부족하면 빠진 정보를 구체적으로 명시하세요. 단순히 '핵심 개념을 골라 보세요'라고 쓰지 마세요."
)

class NotFound(KeyError):
    """The requested material does not exist."""


@dataclass(frozen=True)
class Passage:
    location: str
    text: str


class Extractor(Protocol):
    def read(self, name: str, content: bytes, url: str) -> list[Passage]: ...


class Intelligence(Protocol):
    def organize(self, title: str, passages: list[Passage]) -> dict: ...
    def answer(self, question: str, passages: list[dict]) -> str: ...


class ExternalIntelligence(Protocol):
    def organize(self, title: str, passages: list[Passage], categories: list[str]) -> dict: ...
    def answer(self, question: str, passages: list[dict]) -> str: ...


class Repository(Protocol):
    def category_names(self) -> list[str]: ...
    def rename_category(self, current: str, replacement: str) -> str: ...
    def insert(self, item: dict, content: bytes) -> tuple[str, bool]: ...
    def get(self, item_id: str) -> dict: ...
    def original(self, item_id: str) -> bytes: ...
    def finish(self, item_id: str, passages: list[Passage], fields: dict, *, generation: int | None = None) -> bool: ...
    def search(self, query: str, category: str, kind: str, after: str, before: str, recent: bool) -> list[dict]: ...
    def update(self, item_id: str, fields: dict, *, generation: int | None = None) -> bool: ...
    def delete(self, item_id: str) -> None: ...
    def retry(self, item_id: str) -> bool: ...
    def update_recommendation(self, item_id: str, state: str, due: str) -> dict: ...
    def save_task(self, item: dict, content: bytes, passages: list[Passage]) -> None: ...
    def pending(self) -> list[str]: ...


class Library:
    def __init__(self, repository: Repository, extractor: Extractor,
                 local: Intelligence, external: ExternalIntelligence | None = None, external_enabled=lambda: True):
        self.repo = repository
        self.extractor = extractor
        self.local = local
        self._external = external
        self._external_enabled = external_enabled

    @property
    def external(self):
        return self._external if self._external_enabled() else None

    def add(self, name, content, url="", local_only=True, authored=False, allow_empty=False):
        name = PurePath(name.replace("\\", "/")).name.strip()[:255]
        if not name or not (content or url or allow_empty):
            raise ValueError("파일 또는 텍스트를 입력하세요.")
        kind = "링크" if url else self.kind(name)
        item = dict(id=uuid4().hex, name=name, title=name, url=url, kind=kind,
                    created=datetime.now().astimezone().isoformat(), local_only=local_only,
                    digest=sha256(url.encode() if url else (uuid4().bytes if authored else content)).hexdigest())
        if authored:
            item.update(authored=True, note=content.decode(), title=name.removesuffix(".txt"))
        return self.repo.insert(item, content)

    @staticmethod
    def kind(name):
        ext = PurePath(name).suffix.lower()
        if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}:
            return "이미지"
        if ext in {".xlsx", ".csv", ".tsv"}:
            return "스프레드시트"
        if ext in {".txt", ".md"}:
            return "메모"
        return "문서"

    def get(self, item_id):
        return self.repo.get(item_id)

    def original(self, item_id):
        item = self.get(item_id)
        return item["note"].encode() if item.get("authored") else self.repo.original(item_id)

    def edit(self, item_id, fields):
        item = self.get(item_id)
        if item.get("authored") and "note" in fields and not fields["note"].strip():
            raise ValueError("메모 본문을 입력하세요.")
        self.repo.update(item_id, fields)
        return self.get(item_id)

    def restore(self, item_id, index):
        versions = self.get(item_id)["versions"]
        if type(index) is not int or not 0 <= index < len(versions):
            raise ValueError("복구할 버전을 선택하세요.")
        return self.edit(item_id, versions[index])

    def retry(self, item_id):
        return self.repo.retry(item_id)

    def delete(self, item_id):
        self.repo.delete(item_id)

    def process(self, item_id):
        item = self.get(item_id)
        generation = item.get("generation", 0)
        current = {"generation": generation}
        if item["status"] == "ready" and item["ai_status"] == "pending":
            passages = [Passage(p["location"], p["text"]) for p in item["passages"]]
            self.organize_external(item, passages, generation)
            return
        if not self.repo.update(item_id, {"phase": "extracting"}, **current):
            return
        original = item["note"].encode() if item.get("authored") else self.repo.original(item_id)
        reason = ""
        try:
            if not original and not item["url"]:
                raise ValueError("파일 크기가 0바이트입니다. 원본 파일을 확인하세요.")
            passages = self.extractor.read(item["name"], original, item["url"])
            passages = [p for p in passages if p.text.strip()]
        except (ValueError, OSError) as error:
            passages, reason = [], str(error)
        if not self.repo.update(item_id, {"phase": "organizing"}, **current):
            return
        fields = self.local.organize(item["name"], passages)
        external_pending = bool(passages and not item["local_only"])
        fields.update(status="ready" if passages else "metadata",
                      reason=reason or ("" if passages else {
                          "이미지": "이미지에서 검색할 글자를 찾지 못했습니다. 원본은 열 수 있습니다.",
                      }.get(item["kind"], "검색할 본문을 추출하지 못했습니다. 원본이나 링크를 확인하세요.")),
                      ai_status="pending" if external_pending else "local", ai_reason="", phase="done")
        if not self.repo.finish(item_id, passages, fields, **current) or not external_pending:
            return
        self.organize_external(item, passages, generation)

    def organize_external(self, item, passages, generation):
        reason = "AI 분류·요약 중 오류가 발생했습니다."
        try:
            provider = self.external
            current = self.repo.get(item["id"])
            if current.get("generation", 0) != generation or current["local_only"]:
                return
            if provider is None:
                self.repo.update(item["id"], {"ai_status": "unavailable",
                                              "ai_reason": "구독 AI를 켠 뒤 다시 시도하세요."},
                                 generation=generation)
                return
            fields = provider.organize(item["name"], passages, self.repo.category_names())
            self.repo.finish(item["id"], passages, {**fields, "ai_status": "external", "ai_reason": ""},
                             generation=generation)
            return
        except HTTPError as error:
            reason = {
                401: "ChatGPT 계정 연결을 확인하세요.",
                403: "ChatGPT 구독 권한을 확인하세요.",
                429: "ChatGPT 사용 한도 또는 요청 제한을 확인하세요.",
            }.get(error.code, reason)
        except TimeoutError:
            reason = "AI 응답 시간이 초과됐습니다."
        except URLError as error:
            reason = ("AI 응답 시간이 초과됐습니다." if isinstance(error.reason, TimeoutError)
                      else "AI 서버에 연결하지 못했습니다.")
        except ValueError:
            pass
        except OSError:
            reason = "AI 서버에 연결하지 못했습니다."
        self.repo.update(item["id"], {"ai_status": "unavailable", "ai_reason": reason},
                         generation=generation)

    def rename_category(self, current, replacement):
        return self.repo.rename_category(current, replacement)

    def run_task(self, task, item_ids, extra="", job_id=None):
        if not isinstance(task, str) or task not in AI_TASKS:
            raise ValueError("AI 작업을 선택하세요.")
        if (not isinstance(item_ids, list) or not 1 <= len(item_ids) <= 6
                or any(not isinstance(value, str) for value in item_ids)
                or len(set(item_ids)) != len(item_ids)):
            raise ValueError("서로 다른 자료를 1~6개 선택하세요.")
        if not isinstance(extra, str) or len(extra) > 300:
            raise ValueError("추가 요청은 300자까지 입력할 수 있습니다.")
        if task == "custom" and not extra.strip():
            raise ValueError("AI에 요청할 내용을 입력하세요.")
        if job_id is not None:
            from uuid import UUID
            try:
                job_id = UUID(job_id).hex
            except (ValueError, TypeError, AttributeError) as error:
                raise ValueError("작업 ID를 확인하세요.") from error
            try:
                existing = self.repo.get(job_id)
            except NotFound:
                pass
            else:
                if existing.get("task_result", {}).get("task") != task:
                    raise ValueError("이미 사용된 작업 ID입니다.")
                return dict(existing["task_result"], id=job_id)
        provider = self.external
        if provider is None:
            raise ValueError("구독 AI를 먼저 켜세요.")
        items = [self.repo.get(item_id) for item_id in item_ids]
        invalid = [item["title"] for item in items if item["local_only"] or not item["passages"]]
        if invalid:
            raise ValueError("본문 또는 외부 처리 허용을 확인하세요. " + ", ".join(invalid))
        sources = []
        for index, item in enumerate(items, 1):
            passages = item["passages"]
            text = "\n\n".join(f'{p["location"]} · {p["text"]}' for p in passages[:20])[:4500]
            sources.append(dict(passages[0], id=item["id"], title=item["title"],
                                position=index, model_text=text))
        question = AI_TASKS[task] + ("\n사용자 요청: " + extra if extra else "") + "\n" + NEXT_ACTIVITY
        answer = provider.answer(question, sources)
        for source in sources:
            source.pop("model_text")
        result = {"task": task, "answer": answer, "sources": sources}
        if job_id is None:
            return {"answer": answer, "sources": sources}
        try:
            self.save_task(job_id, result)
        except (OSError, StorageError):
            return dict(result, id=job_id, unsaved=True)
        return dict(result, id=job_id)

    def save_task(self, job_id, result):
        from uuid import UUID
        try:
            job_id = UUID(job_id).hex
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError("작업 ID를 확인하세요.") from error
        if (not isinstance(result, dict) or result.get("task") not in AI_TASKS
                or not isinstance(result.get("answer"), str) or not isinstance(result.get("sources"), list)
                or len(result["sources"]) > 6 or any(
                    not isinstance(source, dict) or not isinstance(source.get("title"), str)
                    for source in result["sources"])):
            raise ValueError("보관할 AI 결과 형식을 확인하세요.")
        result = {key: result[key] for key in ("task", "answer", "sources")}
        titles = {"key_points": "요점 정리", "quiz": "문제 만들기", "assignment": "과제 도움", "custom": "직접 요청"}
        title = titles[result["task"]]
        if result["sources"]:
            title += " · " + result["sources"][0]["title"][:140]
        answer = result["answer"]
        item = dict(id=job_id, digest="task:" + job_id, name=title + ".txt", title=title,
                    kind="AI 결과", url="", category="AI 결과", tags=[], note="", summary=answer[:250],
                    created=datetime.now().astimezone().isoformat(), local_only=True, status="ready",
                    phase="done", generation=0, reason="", ai_status="local", edited=[], versions=[],
                    task_result=result, recommendation=recommend({}, result["task"], result["sources"]))
        self.repo.save_task(item, answer.encode(), [Passage("AI 결과", answer)])

    def update_recommendation(self, item_id, state, due):
        return self.repo.update_recommendation(item_id, state, due)

    def search(self, query="", category="", kind=""):
        today = datetime.now().date()
        start = end = ""
        if "지난달" in query:
            boundary = today.replace(day=1)
            start = (boundary - timedelta(days=1)).replace(day=1).isoformat()
            end = boundary.isoformat()
        elif "지난주" in query:
            boundary = today - timedelta(days=today.weekday())
            start, end = (boundary - timedelta(days=7)).isoformat(), boundary.isoformat()
        cleaned = re.sub(r"지난달|지난주|지난번(?:에)?|찾아\s*줘|보여\s*줘|저장한|모은|받은", " ", query)
        return self.repo.search(cleaned, category, kind, start, end, "지난번" in query)

    def answer(self, question, item_ids, use_external=False):
        matches = self.search(question) if question else []
        ranked = {item["id"]: item for item in matches}
        items = [(ranked.get(item_id) or self.repo.get(item_id)) for item_id in item_ids[:6]] if item_ids else matches[:6]
        sources = []
        for item in items:
            passages = item.get("passages") or self.repo.get(item["id"])["passages"]
            passage = next((p for p in passages if p["text"] == item.get("excerpt")), None)
            if not passage and passages:
                passage = passages[0]
            if passage:
                sources.append(dict(id=item["id"], title=item["title"], position=len(sources) + 1,
                                    local_only=item["local_only"], **passage))
        provider = self.external if use_external else self.local
        if use_external and (not provider or any(source["local_only"] for source in sources)):
            raise ValueError("외부 요약에는 연결된 모델과 외부 처리를 허용한 자료가 필요합니다.")
        return {"answer": provider.answer(question, sources), "sources": sources}

