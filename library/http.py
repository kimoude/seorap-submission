from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
import json
from pathlib import PurePath
from .extract import decode_text
from mimetypes import guess_type
from pathlib import Path
import re
from urllib.parse import parse_qs, quote, urlsplit

from .core import NotFound

MAX_FILE = 200 * 1024 * 1024
DEMO = {
    "브랜드 리뉴얼 사례.txt": "브랜드 프로젝트 회의\n기존 고객의 인지도를 유지하면서 로고와 패키지를 개편한 사례.\n리뉴얼 후 오프라인 매장 방문율을 비교했다.",
    "동아리 행사 예산.csv": "항목,예산,비고\n인쇄비,55000,학교 동아리 행사 포스터\n간식비,80000,참여 학생 40명",
    "제주 여행 준비.txt": "가족 여행 일정\n토요일 오전 10시 렌터카를 인수하고 동문시장에 들른다.\n렌터카 예약번호 JEJU-428.",
    "전시 디자인 노트.md": "# 전시 디자인\n독서 모임에서 읽은 색채 관련 책과 타이포그래피 참고 자료를 모았다.",
}


def handler(library, static, session=None, *, remote_origin=None, remote_user=None):
    remote_host = urlsplit(remote_origin).netloc if remote_origin else None
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def do_PATCH(self):
            self.dispatch("PATCH")

        def do_DELETE(self):
            self.dispatch("DELETE")

        def send(self, body, status=200, kind="application/json; charset=utf-8", headers=None):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; script-src 'self' 'sha256-TXQtlLv9hkrPD55l4tCZbV94hPBYXzUd42IGR1ZWUjY='")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def json(self, value, status=200):
            self.send(json.dumps(value, ensure_ascii=False).encode(), status)

        def read(self, limit, *, allow_empty=False):
            length = int(self.headers.get("Content-Length", "0"))
            if not (0 if allow_empty else 1) <= length <= limit:
                raise ValueError("파일이 비어 있거나 허용 크기를 초과했습니다.")
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError("업로드가 중단되었습니다.")
            return data

        def object(self):
            value = json.loads(self.read(2_000_000))
            if not isinstance(value, dict):
                raise ValueError("입력 형식을 확인하세요.")
            return value

        def dispatch(self, method):
            self.connection.settimeout(60)
            try:
                host = self.headers.get("Host", "")
                if remote_host:
                    if (self.headers.get_all("Host") != [remote_host]
                            or self.headers.get_all("Tailscale-User-Login") != [remote_user]):
                        return self.json({"error": "허용된 Tailscale 계정으로 접속하세요."}, 403)
                    if method != "GET" and self.headers.get_all("Origin") != [remote_origin]:
                        return self.json({"error": "서랍의 HTTPS 주소에서 요청하세요."}, 403)
                elif not re.fullmatch(r"(localhost|127\.0\.0\.1)(:\d+)?", host):
                    return self.json({"error": "로컬 주소로 접속하세요."}, 403)
                if method != "GET" and (self.headers.get("X-Library-Request") != "1"
                        or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                    return self.json({"error": "웹앱에서 요청하세요."}, 403)
                self.route(method)
            except NotFound:
                self.json({"error": "자료를 찾을 수 없습니다."}, 404)
            except (ValueError, TypeError, AttributeError):
                self.json({"error": "입력 형식, 파일 크기 또는 연결 상태를 확인하세요."}, 400)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                self.json({"error": "요청을 처리하지 못했습니다. 잠시 후 다시 시도하세요."}, 500)

        def route(self, method):
            parsed = urlsplit(self.path)
            path, query = parsed.path, parse_qs(parsed.query)
            if remote_host and (path == "/auth/callback" or
                                method != "GET" and path.startswith("/api/ai/")):
                return self.json({"error": "서버 PC에서 AI 연결을 관리하세요."}, 403)
            def param(key, default=""):
                return query.get(key, [default])[0]

            if method == "GET" and path == "/api/health":
                return self.json({"ok": True, "external": library.external is not None})
            if path == "/auth/callback" and method == "GET" and session:
                try:
                    session.complete({key: values[0] for key, values in query.items()})
                    outcome = "connected"
                except Exception:
                    outcome = "failed"
                return self.send(b"", 303, headers={"Location": "/?chatgpt=" + outcome})
            if path == "/api/ai/status" and method == "GET":
                status = session.connection_status() if session else {"mode": "local", "connected": False}
                if remote_host:
                    status.pop("email", None)
                    status["remote"] = True
                return self.json(status)
            if path.startswith("/api/ai/") and method == "POST" and session:
                action = path.rsplit("/", 1)[-1]
                try:
                    if action == "login":
                        return self.json({"url": session.begin()})
                    if action == "enable":
                        if self.object().get("credits_disabled") is not True:
                            raise ValueError("앱의 크레딧 사용을 끈 뒤 확인하세요.")
                        session.enable()
                        return self.json(session.status())
                    if action == "logout":
                        return self.json({"revoked": session.disconnect()})
                except ValueError as error:
                    return self.json({"error": str(error)}, 400)
                except OSError:
                    return self.json({"error": "OpenAI 서버 응답을 받지 못했습니다. 연결을 확인하고 다시 시도하세요."}, 502)
            if method == "GET" and path == "/api/items":
                return self.json(library.search(param("q")[:300], param("category"), param("kind")))
            if method == "POST" and path == "/api/exports/pdf":
                from .pdf_export import task_pdf
                data = self.object()
                title, text = data.get("title"), data.get("text")
                if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 120
                        or not isinstance(text, str) or not 1 <= len(text.strip()) <= 200_000):
                    return self.json({"error": "PDF로 저장할 제목과 본문을 확인하세요."}, 400)
                return self.send(task_pdf(title, text), kind="application/pdf",
                                 headers={"Content-Disposition": "attachment; filename*=UTF-8''" +
                                          quote(title + ".pdf", safe="")})
            if method == "POST" and path == "/api/files":
                item_id, created = library.add(param("name"), self.read(MAX_FILE, allow_empty=True),
                                               local_only=param("external") != "1", allow_empty=True)
                return self.json({"id": item_id, "created": created}, 202 if created else 200)
            if method == "POST" and path == "/api/capture":
                data = self.object()
                url, content = data.get("url", "").strip(), data.get("text", "").strip()
                if url:
                    address = urlsplit(url)
                    if address.scheme not in {"http", "https"} or not address.hostname or address.username or address.password:
                        raise ValueError
                    name = data.get("title", "").strip() or address.hostname
                else:
                    name = (data.get("title", "").strip() or "제목 없는 메모") + ".txt"
                if not url and len(content) > 5000:
                    raise ValueError
                item_id, created = library.add(name, content.encode(), url=url, local_only=data.get("external") is not True, authored=not url)
                if url and content and created:
                    library.edit(item_id, {"note": content[:5000]})
                return self.json({"id": item_id, "created": created}, 202 if created else 200)
            if method == "POST" and path == "/api/demo":
                return self.json({"added": sum(library.add(name, content.encode())[1] for name, content in DEMO.items())}, 202)
            if method == "POST" and path == "/api/ai-tasks/save":
                data = self.object()
                library.save_task(data.get("id"), data.get("result"))
                return self.json({"saved": True})
            if method == "POST" and path == "/api/ai-tasks":
                data = self.object()
                try:
                    return self.json(library.run_task(data.get("task"), data.get("ids"), data.get("extra", ""), data.get("job_id")))
                except OSError:
                    return self.json({"error": "AI 응답을 받지 못했습니다. 연결이나 사용 한도를 확인하세요."}, 502)
                except ValueError as error:
                    return self.json({"error": str(error)}, 400)
            if method == "PATCH" and path == "/api/categories":
                data = self.object()
                try:
                    return self.json({"name": library.rename_category(data.get("name"), data.get("new_name"))})
                except ValueError as error:
                    return self.json({"error": str(error)}, 400)
            if method == "POST" and path == "/api/answer":
                data = self.object()
                ids = data.get("ids", [])
                if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    raise ValueError
                try:
                    return self.json(library.answer(data.get("question", "")[:300], ids, data.get("external") is True))
                except (ValueError, OSError) as error:
                    return self.json({"error": str(error) if isinstance(error, ValueError) else "외부 AI 응답을 받지 못했습니다."}, 400)
            match = re.fullmatch(r"/api/items/([a-f0-9]{32})(?:/(original|download|retry|restore|recommendation))?", path)
            if match:
                item_id, action = match.groups()
                if method == "PATCH" and action == "recommendation":
                    data = self.object()
                    return self.json(library.update_recommendation(item_id, data.get("state"), data.get("date", "")))
                item = library.get(item_id)
                if method == "GET" and action in {"original", "download"} and not item["url"]:
                    media = guess_type(item["name"])[0] or "application/octet-stream"
                    content = library.original(item_id)
                    suffix = PurePath(item["name"]).suffix.lower()
                    if action == "original" and suffix in {".txt", ".md", ".csv", ".tsv"}:
                        try:
                            return self.send(decode_text(content).encode(), kind="text/plain; charset=utf-8")
                        except ValueError as error:
                            return self.send(str(error).encode(), 422, kind="text/plain; charset=utf-8")
                    inline = action == "original" and media in {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "text/plain"}
                    filename = quote(item["name"], safe="")
                    return self.send(content,
                                     kind=media if inline else "application/octet-stream",
                                     headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename*=UTF-8\'\'{filename}'})
                if method == "GET" and not action:
                    return self.json(item)
                if method == "DELETE" and not action:
                    library.delete(item_id)
                    return self.json({"ok": True})
                if method == "POST" and action == "retry":
                    queued = library.retry(item_id)
                    return self.json({"ok": True, "queued": queued}, 202 if queued else 200)
                if method == "POST" and action == "restore":
                    return self.json(library.restore(item_id, self.object().get("version")))
                if method == "PATCH" and not action:
                    data = self.object()
                    fields = {}
                    for key, limit in {"title": 255, "category": 60, "note": 5000}.items():
                        if key in data:
                            fields[key] = data[key].strip()[:limit]
                    if "title" in fields and not fields["title"]:
                        raise ValueError
                    if "category" in fields and not fields["category"]:
                        fields["category"] = "미분류"
                    if type(data.get("local_only")) is bool:
                        fields["local_only"] = data["local_only"]
                    if "tags" in data:
                        if not isinstance(data["tags"], list):
                            raise ValueError
                        fields["tags"] = list(dict.fromkeys(t.strip()[:40] for t in data["tags"][:12] if t.strip()))
                    try:
                        return self.json(library.edit(item_id, fields))
                    except ValueError as error:
                        return self.json({"error": str(error)}, 400)
            if method == "GET" and not path.startswith("/api/"):
                file = (static / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
                if file.is_relative_to(static) and file.is_file():
                    kind = {".js": "text/javascript", ".mjs": "text/javascript"}.get(file.suffix, guess_type(file.name)[0])
                    return self.send(file.read_bytes(), kind=kind or "application/octet-stream")
            return self.json({"error": "페이지를 찾을 수 없습니다."}, HTTPStatus.NOT_FOUND)
    return Handler

