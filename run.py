import logging
import os
import signal
import socket
import re
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

from library.chatgpt import ChatGPTSession
from library.core import Library, NotFound
from library.extract import Documents
from library.http import handler
from library.intelligence import LocalIntelligence, OpenAIResponses
from library.store import SQLiteLibrary


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    root = Path(__file__).resolve().parent
    data = Path(os.environ.get("LIBRARY_DATA", root / "data"))
    data.mkdir(parents=True, exist_ok=True)
    repository = SQLiteLibrary(data / "library.sqlite3")
    port = int(os.environ.get("LIBRARY_PORT", "8765"))
    public_port = int(os.environ.get("LIBRARY_PUBLIC_PORT", str(port)))
    auth_dir = Path(os.environ.get("LIBRARY_AUTH_DIR", Path.home() / ".shirab"))
    session = ChatGPTSession(auth_dir, f"http://127.0.0.1:{public_port}/auth/callback")
    library = Library(repository, Documents(), LocalIntelligence(), OpenAIResponses(session),
                      external_enabled=lambda: session.status()["mode"] == "subscription")
    stop = Event()

    def work():
        while not stop.is_set():
            for item_id in repository.pending():
                if stop.is_set():
                    return
                try:
                    generation = repository.get(item_id).get("generation", 0)
                except NotFound:
                    continue
                try:
                    library.process(item_id)
                except NotFound:
                    continue
                except Exception:
                    logging.exception("문서 처리 오류")
                    try:
                        repository.update(item_id, {"status": "metadata", "ai_status": "unavailable", "phase": "done", "reason": "본문 처리 중 오류가 발생했습니다."}, generation=generation)
                    except NotFound:
                        pass
            stop.wait(0.45)

    bind = os.environ.get("LIBRARY_BIND", "127.0.0.1")
    with ExitStack() as resources:
        server = resources.enter_context(LocalServer((bind, port), handler(library, root / "web", session)))
        remote_port = os.environ.get("LIBRARY_REMOTE_PORT")
        if remote_port:
            origin = os.environ.get("LIBRARY_REMOTE_ORIGIN", "")
            user = os.environ.get("LIBRARY_REMOTE_USER", "").strip()
            if not re.fullmatch(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net(?::[1-9][0-9]{0,4})?", origin) or not user:
                raise ValueError("원격 접속에는 정확한 Tailscale HTTPS 주소와 계정이 필요합니다.")
            remote = resources.enter_context(LocalServer((bind, int(remote_port)),
                handler(library, root / "web", session, remote_origin=origin, remote_user=user)))
            remote_thread = Thread(target=remote.serve_forever, daemon=True)
            remote_thread.start()
            resources.callback(remote_thread.join)
            resources.callback(remote.shutdown)
        worker = Thread(target=work, daemon=True)
        worker.start()
        print(f"Local: http://127.0.0.1:{port}", flush=True)
        server.timeout = 0.5
        previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())
        try:
            while not stop.is_set():
                server.handle_request()
        except KeyboardInterrupt:
            pass
        finally:
            signal.signal(signal.SIGTERM, previous)
            stop.set()
            worker.join(timeout=20)


if __name__ == "__main__":
    main()

