"""Download delle risorse al primo avvio: checksum, interruzioni, ripresa, rename atomico."""
import gzip
import hashlib
import http.server
import io
import json
import threading
import zipfile

import pytest

from app import assets, config
from app.food import search

from .fooddb_helpers import FakeEncoder, build_foods_db


class Server:
    """Server HTTP locale: files {nome: byte}; cut = byte dopo cui chiude la connessione; range = supporta Range."""

    def __init__(self):
        self.files, self.cut, self.range, self.requests = {}, None, True, []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.requests.append((self.path, self.headers.get("Range")))
                data = outer.files.get(self.path.split("?")[0].lstrip("/"))
                if data is None:
                    self.send_error(404)
                    return
                start = 0
                rng = self.headers.get("Range")
                if rng and outer.range:
                    start = int(rng.split("=")[1].split("-")[0])
                    if start >= len(data):
                        self.send_error(416)
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                body = data[start:]
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if outer.cut is not None:
                    body = body[:outer.cut]
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def publish(self, name: str, data: bytes, digest: str | None = None):
        self.files[name] = data
        self.files[name + ".sha256"] = f"{digest or hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        return f"{self.url}/{name}"


@pytest.fixture()
def server():
    s = Server()
    yield s
    s.httpd.shutdown()


@pytest.fixture()
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", d)
    monkeypatch.setattr(config, "FOOD_DB_PATH", "")
    monkeypatch.setattr(config, "FOOD_DB_SHA256", "")
    monkeypatch.setattr(config, "EXERCISE_IMAGES_SHA256", "")
    monkeypatch.setattr(search, "get_encoder", lambda model=None: FakeEncoder())
    for a in assets.ASSETS:
        a.state = {"status": "idle"}
    return d


def asset(name):
    return next(a for a in assets.ASSETS if a.name == name)


def foods_package(tmp_path) -> bytes:
    db = build_foods_db(tmp_path / "src-foods.db")
    return gzip.compress(db.read_bytes())


def images_package(files: dict, manifest_files: int | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
        z.writestr("manifest.json", json.dumps({"commit": "abc", "files": manifest_files or len(files)}))
    return buf.getvalue()


def test_foods_db_download_verify_install(server, data, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", foods_package(tmp_path)))
    assert asset("foods_db") in assets.pending()
    assert assets.fetch(asset("foods_db")) is True
    assert (data / "foods.db").exists()
    assert sorted(p.name for p in data.iterdir()) == ["foods.db"]           # niente .part né .tmp
    assert asset("foods_db").state["status"] == "ready" and not assets.pending()


def test_wrong_checksum_installs_nothing(server, data, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", foods_package(tmp_path), "0" * 64))
    assert assets.fetch(asset("foods_db")) is False
    assert list(data.iterdir()) == []                                         # né foods.db né .part
    st = asset("foods_db").state
    assert st["status"] == "error" and "checksum" in st["error"]


def test_sha256_from_env_wins(server, data, tmp_path, monkeypatch):
    pkg = foods_package(tmp_path)
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", pkg))
    monkeypatch.setattr(config, "FOOD_DB_SHA256", "f" * 64)                  # versione fissata nel .env: diversa
    assert assets.fetch(asset("foods_db")) is False and not (data / "foods.db").exists()


def test_interrupted_download_then_resume(server, data, tmp_path, monkeypatch):
    pkg = foods_package(tmp_path)
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", pkg))
    server.cut = len(pkg) // 2
    assert assets.fetch(asset("foods_db")) is False
    assert not (data / "foods.db").exists()
    part = data / "foods.db.gz.part"
    assert part.exists() and part.stat().st_size == len(pkg) // 2
    assert "interrotto" in asset("foods_db").state["error"]

    server.cut = None                                                          # riavvio: riprende con Range
    assert assets.fetch(asset("foods_db")) is True
    assert (data / "foods.db").exists() and not part.exists()
    assert server.requests[-1] == ("/foods.db.gz", f"bytes={len(pkg) // 2}-")


def test_resume_without_range_support_restarts(server, data, tmp_path, monkeypatch):
    pkg = foods_package(tmp_path)
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", pkg))
    (data / "foods.db.gz.part").write_bytes(b"spazzatura")
    server.range = False
    assert assets.fetch(asset("foods_db")) is True


def test_corrupt_package_with_valid_checksum(server, data, monkeypatch):
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", gzip.compress(b"non sono sqlite")))
    assert assets.fetch(asset("foods_db")) is False
    assert sorted(p.name for p in data.iterdir()) == ["foods.db.gz.part"]   # né foods.db né foods.db.tmp


def test_images_install_with_marker_last(server, data, monkeypatch):
    (data / "exercises" / "Air_Bike").mkdir(parents=True)
    (data / "exercises" / "Air_Bike" / "0.jpg").write_bytes(b"vecchia, scaricata al volo")
    pkg = images_package({"Air_Bike/0.jpg": b"img0", "Air_Bike/1.jpg": b"img1", "Squat/0.jpg": b"sq"})
    monkeypatch.setattr(config, "EXERCISE_IMAGES_URL", server.publish("exercise-images.zip", pkg))
    assert assets.fetch(asset("exercise_images")) is True
    ex = data / "exercises"
    assert (ex / "Air_Bike" / "0.jpg").read_bytes() == b"img0" and (ex / "Squat" / "0.jpg").read_bytes() == b"sq"
    assert json.loads((ex / ".complete").read_text())["commit"] == "abc"
    assert not (data / "exercises.tmp").exists() and not (data / "exercise-images.zip.part").exists()


def test_images_reject_unsafe_or_incomplete_zip(server, data, monkeypatch):
    evil = images_package({"../evil.jpg": b"x"})
    monkeypatch.setattr(config, "EXERCISE_IMAGES_URL", server.publish("exercise-images.zip", evil))
    assert assets.fetch(asset("exercise_images")) is False
    assert not (data.parent / "evil.jpg").exists() and not (data / "exercises" / ".complete").exists()

    short = images_package({"A/0.jpg": b"x"}, manifest_files=2)
    monkeypatch.setattr(config, "EXERCISE_IMAGES_URL", server.publish("exercise-images.zip", short))
    assert assets.fetch(asset("exercise_images")) is False
    assert not (data / "exercises" / ".complete").exists()


def test_start_respects_config(server, data, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FOOD_DB_URL", "")
    monkeypatch.setattr(config, "EXERCISE_IMAGES_URL", "")
    monkeypatch.setattr(config, "AUTO_DOWNLOAD", True)
    assert assets.start() is False                                             # nessun URL
    assert {d["status"] for d in assets.status()} == {"not_configured"}
    monkeypatch.setattr(config, "FOOD_DB_URL", server.publish("foods.db.gz", foods_package(tmp_path)))
    monkeypatch.setattr(config, "AUTO_DOWNLOAD", False)
    assert assets.start() is False                                             # spento nel .env
    build_foods_db(data / "foods.db")
    monkeypatch.setattr(config, "AUTO_DOWNLOAD", True)
    assert assets.start() is False                                             # già presente: niente download
    assert server.requests == []


def test_lazy_image_atomic_and_size_limit(client, monkeypatch):
    from app.errors import NotFound
    from app.gym import exercises
    from app.db import get_engine
    from sqlmodel import Session

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with Session(get_engine()) as s:
        ex_id = next(e for e in json.loads((exercises.DATA / "exercises.json").read_text(encoding="utf-8"))
                     if e.get("images"))["id"]
        monkeypatch.setattr(exercises.urllib.request, "urlopen", lambda url, timeout: Resp(b"jpeg"))
        path = exercises.image_path(s, ex_id, 0)
        assert path.read_bytes() == b"jpeg" and not list(path.parent.glob("*.part"))
        assert exercises.IMAGES_COMMIT in exercises.IMAGE_BASE

        path.unlink()
        monkeypatch.setattr(exercises.urllib.request, "urlopen",
                            lambda url, timeout: Resp(b"x" * (exercises.MAX_IMAGE_BYTES + 1)))
        with pytest.raises(NotFound):
            exercises.image_path(s, ex_id, 0)
        assert not path.exists() and not list(path.parent.glob("*.part"))


class FakeGitHub:
    """API delle release (con token) che rimanda a un indirizzo firmato, servito da Server (senza token)."""

    def __init__(self, files: Server, token: str):
        self.seen = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.seen.append((self.path, self.headers.get("Authorization"), self.headers.get("Accept")))
                if self.headers.get("Authorization") != f"Bearer {token}":
                    self.send_error(404)                     # come GitHub per i repo privati
                    return
                if self.path == "/repos/me/priv/releases/tags/data-1":
                    names = [n for n in files.files]
                    body = json.dumps({"assets": [{"name": n, "url": f"{outer.url}/repos/me/priv/releases/assets/{i}"}
                                                  for i, n in enumerate(names)]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/repos/me/priv/releases/assets/"):
                    assert self.headers.get("Accept") == "application/octet-stream"
                    name = list(files.files)[int(self.path.rsplit("/", 1)[1])]
                    self.send_response(302)
                    self.send_header("Location", f"{files.url}/{name}?firma=x")
                    self.end_headers()
                else:
                    self.send_error(404)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"


def test_private_github_release_with_token(server, data, tmp_path, monkeypatch):
    pkg = foods_package(tmp_path)
    server.publish("foods.db.gz", pkg)
    gh = FakeGitHub(server, "segreto")
    monkeypatch.setattr(assets, "GITHUB_API", gh.url)
    monkeypatch.setattr(config, "FOOD_DB_URL", "https://github.com/me/priv/releases/download/data-1/foods.db.gz")
    monkeypatch.setattr(config, "GITHUB_TOKEN", "segreto")
    server.cut = len(pkg) // 3                                                  # prima interrotto...
    assert assets.fetch(asset("foods_db")) is False
    server.cut = None                                                           # ...poi ripreso
    assert assets.fetch(asset("foods_db")) is True
    assert (data / "foods.db").exists()
    # il token va solo all'API, mai all'indirizzo firmato; la ripresa usa Range sull'indirizzo firmato
    assert all(auth == "Bearer segreto" for _, auth, _ in gh.seen)
    assert server.requests[-1] == ("/foods.db.gz?firma=x", f"bytes={len(pkg) // 3}-")
    gh.httpd.shutdown()


def test_private_github_release_wrong_token(server, data, tmp_path, monkeypatch):
    server.publish("foods.db.gz", foods_package(tmp_path))
    gh = FakeGitHub(server, "segreto")
    monkeypatch.setattr(assets, "GITHUB_API", gh.url)
    monkeypatch.setattr(config, "FOOD_DB_URL", "https://github.com/me/priv/releases/download/data-1/foods.db.gz")
    monkeypatch.setattr(config, "GITHUB_TOKEN", "sbagliato")
    assert assets.fetch(asset("foods_db")) is False
    assert "GITHUB_TOKEN" in asset("foods_db").state["error"] and list(data.iterdir()) == []
    gh.httpd.shutdown()
