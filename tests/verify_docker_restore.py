"""Build, test and restore an isolated Docker deployment without touching user data."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("SHIRAB_VERIFY_PORT", "18765"))
BASE = f"http://127.0.0.1:{PORT}"
PROJECT = "shirab-verify-" + uuid4().hex[:8]


def compose(data, *args, check=True):
    env = dict(os.environ, LIBRARY_DATA_PATH=str(data), LIBRARY_HOST_PORT=str(PORT))
    return subprocess.run(["docker", "compose", "-p", PROJECT, *args],
                          cwd=ROOT, env=env, check=check)


def request(path, content=None):
    req = Request(BASE + path, data=content, headers={"X-Library-Request": "1"})
    with urlopen(req, timeout=10) as response:
        return response.read()


def wait_for_item(item_id):
    deadline = monotonic() + 30
    while monotonic() < deadline:
        item = json.loads(request("/api/items/" + item_id))
        if item["status"] == "ready":
            return item
        if item["status"] == "metadata":
            raise RuntimeError(item["reason"])
        sleep(.5)
    raise TimeoutError("The test document was not indexed.")


def main():
    with TemporaryDirectory(prefix="shirab-docker-") as tmp:
        original = Path(tmp, "original")
        restored = Path(tmp, "restored")
        original.mkdir()
        restored.mkdir()
        try:
            compose(original, "up", "--build", "-d", "--wait")
            raw = b"# Docker restore check\nUnique searchable marker harbor-254."
            item = json.loads(request("/api/files?" + urlencode({"name": "restore.md"}), raw))["id"]
            wait_for_item(item)
            compose(original, "down")
            with closing(sqlite3.connect(original / "library.sqlite3")) as src, \
                    closing(sqlite3.connect(restored / "library.sqlite3")) as dst:
                src.backup(dst)
            compose(restored, "up", "-d", "--wait")
            assert request(f"/api/items/{item}/original") == raw
            hits = json.loads(request("/api/items?" + urlencode({"q": "harbor"})))
            assert any(hit["id"] == item for hit in hits)
            print("Docker image, healthy containers, original file and search after restore verified.")
        finally:
            compose(restored, "down", "--volumes", check=False)


if __name__ == "__main__":
    main()
