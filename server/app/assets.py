"""Risorse grandi scaricate al primo avvio nel volume data/: il DB alimenti e le immagini degli esercizi.

Non stanno nel repository né nell'immagine Docker. Se mancano e l'URL è configurato, all'avvio un thread:
  1. legge il checksum (URL + ".sha256", oppure *_SHA256 nel .env, che ha la precedenza);
  2. scarica il pacchetto in data/<nome>.part calcolando lo sha256 (riprende con Range se il server lo supporta);
  3. con checksum diverso cancella il .part e si ferma (riprova al riavvio successivo);
  4. installa in uno spazio temporaneo e solo alla fine sposta con un rename atomico.
Un download interrotto non lascia mai un foods.db a metà, né il segno .complete delle immagini.
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import config

CHUNK = 1 << 20
TIMEOUT = 30


@dataclass
class Asset:
    name: str
    label: str
    filename: str                                   # nome del pacchetto scaricato (per il .part)
    url: Callable[[], str]
    sha256: Callable[[], str]
    installed: Callable[[], bool]
    install: Callable[[Path], None]                 # pacchetto verificato -> installato
    space_factor: float                             # spazio libero richiesto, in multipli del pacchetto
    workdir: Callable[[], Path]                     # dove scaricare il .part (stesso disco della destinazione)
    on_ready: Callable[[], None] | None = None
    state: dict = field(default_factory=lambda: {"status": "idle"})


class AssetError(RuntimeError):
    pass


# ---------- DB alimenti ----------

def _install_foods(package: Path):
    target = config.food_db_path()
    tmp = target.with_name(target.name + ".tmp")
    tmp.unlink(missing_ok=True)
    try:
        with gzip.open(package, "rb") as src, tmp.open("wb") as dst:
            shutil.copyfileobj(src, dst, CHUNK * 4)
        from .food import localdb
        conn = localdb.connect(tmp, readonly=True)
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            n = conn.execute("SELECT max(rowid) FROM foods").fetchone()[0] or 0
        finally:
            conn.close()
        if "embedding_model" not in meta or n <= 0:
            raise AssetError("foods.db non valido: tabella meta o alimenti mancanti")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _foods_ready():
    from .food import search
    search._meta_cache.clear()
    search._bits_cache.clear()
    try:
        search.warmup()                              # modello e indice in memoria prima della prima ricerca
    except Exception as e:
        print(f"[assets] ricerca alimenti non preparata: {e}")


# ---------- immagini degli esercizi ----------

def exercises_dir() -> Path:
    return config.DATA_DIR / "exercises"


def _safe_member(name: str) -> bool:
    p = Path(name)
    return not (name.startswith(("/", "\\")) or p.is_absolute() or ".." in p.parts or ":" in name)


def _install_images(package: Path):
    target, tmp = exercises_dir(), config.DATA_DIR / "exercises.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        with zipfile.ZipFile(package) as z:
            bad = [n for n in z.namelist() if not _safe_member(n)]
            if bad:
                raise AssetError(f"pacchetto immagini non valido: percorso {bad[0]!r}")
            z.extractall(tmp)
        manifest_path = tmp / "manifest.json"
        if not manifest_path.exists():
            raise AssetError("pacchetto immagini non valido: manca manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = [p for p in tmp.rglob("*") if p.is_file() and p != manifest_path]
        if len(files) != manifest.get("files"):
            raise AssetError(f"pacchetto immagini incompleto: {len(files)} file invece di {manifest.get('files')}")
        # file per file con rename atomici; le immagini già scaricate al volo vengono sostituite
        for p in files:
            dest = target / p.relative_to(tmp)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dest)
        # il segno di completamento si scrive per ultimo
        done = target / ".complete"
        done.with_suffix(".tmp").write_text(json.dumps(manifest), encoding="utf-8")
        os.replace(done.with_suffix(".tmp"), done)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


ASSETS = [
    Asset("exercise_images", "Immagini degli esercizi", "exercise-images.zip",
          url=lambda: config.EXERCISE_IMAGES_URL, sha256=lambda: config.EXERCISE_IMAGES_SHA256,
          installed=lambda: (exercises_dir() / ".complete").exists(), install=_install_images, space_factor=2.2,
          workdir=lambda: config.DATA_DIR),
    Asset("foods_db", "DB alimenti", "foods.db.gz",
          url=lambda: config.FOOD_DB_URL, sha256=lambda: config.FOOD_DB_SHA256,
          installed=lambda: config.food_db_path().exists(), install=_install_foods, space_factor=2.8,
          workdir=lambda: config.food_db_path().parent, on_ready=_foods_ready),
]
_lock = threading.Lock()


# ---------- download ----------

GITHUB_API = "https://api.github.com"
_GITHUB_RELEASE = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/([^/?#]+)$")


def _open(url: str, headers: dict | None = None):
    m = _GITHUB_RELEASE.match(url)
    if m and config.GITHUB_TOKEN:
        return _open_github_asset(*m.groups(), headers or {})
    req = urllib.request.Request(url, headers={"User-Agent": "health-tracker", **(headers or {})})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _open_github_asset(owner: str, repo: str, tag: str, name: str, headers: dict):
    """Asset di una release di un repository privato: l'URL della pagina non accetta il token, serve l'API.

    L'API risponde con un redirect a un indirizzo firmato (temporaneo), che si segue senza il token.
    """
    import urllib.error
    auth = {"Authorization": f"Bearer {config.GITHUB_TOKEN}", "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "health-tracker"}
    req = urllib.request.Request(f"{GITHUB_API}/repos/{owner}/{repo}/releases/tags/{tag}",
                                 headers={**auth, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            release = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise AssetError(f"release {tag} di {owner}/{repo} non accessibile (errore {e.code}): "
                             "controlla GITHUB_TOKEN e il nome del tag") from e
        raise
    asset = next((a for a in release.get("assets") or [] if a.get("name") == name), None)
    if asset is None:
        raise AssetError(f"{name} non trovato nella release {tag} di {owner}/{repo}")
    req = urllib.request.Request(asset["url"], headers={**auth, "Accept": "application/octet-stream"})
    try:
        return urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        location = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
        if not location:
            raise
    signed = urllib.request.Request(location, headers={"User-Agent": "health-tracker", **headers})
    return urllib.request.urlopen(signed, timeout=TIMEOUT)


def _expected_sha256(asset: Asset) -> str:
    digest = asset.sha256()
    if not digest:
        with _open(asset.url() + ".sha256") as r:
            digest = r.read(4096).decode("utf-8", "replace").split()[0].lower() if r else ""
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        raise AssetError(f"checksum non valido per {asset.label}: {digest!r}")
    return digest


def _set(asset: Asset, **kw):
    asset.state = {**asset.state, **kw}


def _download(asset: Asset, part: Path) -> str:
    """Scarica (o riprende) il pacchetto nel .part e restituisce il suo sha256."""
    import urllib.error
    h = hashlib.sha256()
    have = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    try:
        r = _open(asset.url(), headers)
    except urllib.error.HTTPError as e:
        if have and e.code == 416:                         # .part già lungo quanto (o più) del file: si ricomincia
            part.unlink()
            return _download(asset, part)
        raise
    with r:
        if have and r.status == 206:                      # ripresa: l'hash parte dai byte già scaricati
            with part.open("rb") as f:
                while chunk := f.read(CHUNK):
                    h.update(chunk)
            mode = "ab"
            total = have + int(r.headers.get("Content-Length") or 0)
        else:
            have, mode = 0, "wb"
            total = int(r.headers.get("Content-Length") or 0)
        if total:
            free = shutil.disk_usage(part.parent).free + have
            if free < total * asset.space_factor:
                raise AssetError(f"spazio insufficiente: servono {total * asset.space_factor / 1e9:.1f} GB, "
                                 f"liberi {free / 1e9:.1f} GB")
        _set(asset, status="downloading", total=total, done=have)
        last = 0.0
        with part.open(mode) as f:
            while chunk := r.read(CHUNK):
                f.write(chunk)
                h.update(chunk)
                have += len(chunk)
                if time.monotonic() - last > 0.5:
                    _set(asset, done=have)
                    last = time.monotonic()
        _set(asset, done=have)
        if total and have != total:
            raise AssetError(f"download interrotto ({have} di {total} byte)")
    return h.hexdigest()


def fetch(asset: Asset) -> bool:
    """Scarica e installa una risorsa. True se installata; gli errori finiscono nello stato e nei log."""
    part = asset.workdir() / f"{asset.filename}.part"
    try:
        part.parent.mkdir(parents=True, exist_ok=True)
        expected = _expected_sha256(asset)
        print(f"[assets] {asset.label}: download da {asset.url()}")
        digest = _download(asset, part)
        _set(asset, status="verifying")
        if digest != expected:
            part.unlink(missing_ok=True)
            raise AssetError(f"checksum diverso (atteso {expected[:12]}…, ricevuto {digest[:12]}…): file scartato")
        print(f"[assets] {asset.label}: checksum verificato, installo")
        _set(asset, status="installing")
        asset.install(part)
        part.unlink(missing_ok=True)
        _set(asset, status="ready", error=None)
        print(f"[assets] {asset.label}: pronto")
        if asset.on_ready:
            asset.on_ready()
        return True
    except Exception as e:
        _set(asset, status="error", error=str(e))
        print(f"[assets] {asset.label}: errore: {e}")
        return False


def pending() -> list[Asset]:
    return [a for a in ASSETS if a.url() and not a.installed()]


def run_pending():
    with _lock:
        for asset in pending():
            fetch(asset)


def start() -> bool:
    """All'avvio: scarica in background le risorse che mancano. False se non c'è niente da fare."""
    if not config.AUTO_DOWNLOAD or not pending():
        return False
    for a in pending():
        _set(a, status="waiting")
    threading.Thread(target=run_pending, daemon=True, name="assets").start()
    return True


def status() -> list[dict]:
    out = []
    for a in ASSETS:
        if a.installed():
            st = {"status": "ready"}
        elif not a.url():
            st = {"status": "not_configured"}
        else:
            st = dict(a.state)
        out.append({"name": a.name, "label": a.label, **st})
    return out
