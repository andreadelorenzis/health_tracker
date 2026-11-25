"""Screenshots (PNG) and short GIFs of every section, for the README. Run it against a server filled with
scripts/seed_demo.py, never against your real data.

Needs Playwright (pip install playwright; it drives the installed Chrome, no browser download) and ffmpeg for GIFs:
    python scripts/screenshots.py http://127.0.0.1:8091 --out docs/screenshots [--no-gif]
"""
import argparse
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

DESKTOP = {"width": 1440, "height": 960}
MOBILE = {"width": 390, "height": 844}

# file name, hash route, full page?
PAGES = [
    ("dashboard", "#/", True),
    ("load", "#/load", True),
    ("activities", "#/activities", False),
    ("runs", "#/runs", False),
    ("runs-trends", "#/runs/trends", True),
    ("run-detail", "#/run/{run_id}", True),
    ("gym", "#/gym", True),
    ("gym-templates", "#/gym/templates", False),
    ("gym-template-editor", "#/gym/templates/{template_id}", True),
    ("gym-session", "#/gym/history/{session_id}", True),
    ("gym-exercises", "#/gym/exercises", False),
    ("gym-exercise", "#/gym/exercises/Barbell_Squat", True),
    ("gym-body", "#/gym/body", True),
    ("sleep", "#/sleep", True),
    ("data", "#/data", True),
    ("food", "#/food", True),
    ("food-stats", "#/food/stats", True),
    ("food-saved", "#/food/saved", False),
    ("settings", "#/settings", True),
]
MOBILE_PAGES = [("mobile-dashboard", "#/"), ("mobile-food", "#/food"), ("mobile-gym", "#/gym")]


def get(base: str, path: str):
    with urllib.request.urlopen(f"{base}{path}", timeout=30) as r:
        return json.load(r)


def ids(base: str) -> dict:
    runs = get(base, "/api/runs?limit=50")["runs"]
    longest = max(runs, key=lambda r: r["distance_m"])
    sessions = get(base, "/api/gym/sessions?limit=5")
    sessions = sessions.get("sessions", sessions) if isinstance(sessions, dict) else sessions
    templates = get(base, "/api/gym/templates")
    templates = templates.get("templates", templates) if isinstance(templates, dict) else templates
    return {"run_id": longest["id"], "session_id": sessions[0]["id"], "template_id": templates[0]["id"]}


def settle(page, ms: int = 900):
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def shoot(page, base: str, route: str, path: Path, full: bool):
    page.goto(f"{base}/{route}")
    settle(page)
    page.screenshot(path=str(path), full_page=full)
    print(f"  {path.name}")


def to_gif(video: Path, gif: Path, width: int = 800, fps: int = 7):
    palette = video.with_suffix(".png")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf",
                    f"fps={fps},scale={width}:-1:flags=lanczos,palettegen=stats_mode=diff", str(palette)], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(palette), "-lavfi",
                    f"fps={fps},scale={width}:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4",
                    str(gif)], check=True)
    print(f"  {gif.name} ({gif.stat().st_size / 1e6:.1f} MB)")


def tour(browser, base: str, out: Path, tmp: Path):
    """GIF: a walk through the sections from the top bar."""
    ctx = browser.new_context(viewport=DESKTOP, record_video_dir=str(tmp), record_video_size=DESKTOP,
                              color_scheme="light")
    page = ctx.new_page()
    page.goto(f"{base}/#/")
    settle(page, 1500)
    for label in ["Attività", "Corse", "Palestra", "Sonno", "Pasti"]:
        page.click(f"header .nav a:has-text('{label}')")
        settle(page, 1100)
        page.mouse.wheel(0, 450)
        page.wait_for_timeout(600)
    page.click("header a.brand")
    settle(page, 1200)
    video = Path(page.video.path())
    ctx.close()
    to_gif(video, out / "tour.gif")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base")
    ap.add_argument("--out", type=Path, default=Path("docs/screenshots"))
    ap.add_argument("--no-gif", action="store_true")
    ap.add_argument("--gif-only", action="store_true")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    args.out.mkdir(parents=True, exist_ok=True)
    known = ids(base)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for scheme in (() if args.gif_only else ("light", "dark")):
            ctx = browser.new_context(viewport=DESKTOP, color_scheme=scheme, device_scale_factor=1)
            page = ctx.new_page()
            todo = PAGES if scheme == "light" else [x for x in PAGES if x[0] in ("dashboard", "food", "gym-session")]
            for name, route, full in todo:
                shoot(page, base, route.format(**known), args.out / f"{name}{'' if scheme == 'light' else '-dark'}.png", full)
            ctx.close()
        if not args.gif_only:
            ctx = browser.new_context(viewport=MOBILE, device_scale_factor=2, is_mobile=True, has_touch=True)
            page = ctx.new_page()
            for name, route in MOBILE_PAGES:
                shoot(page, base, route, args.out / f"{name}.png", False)
            ctx.close()
        if not args.no_gif and shutil.which("ffmpeg"):
            with tempfile.TemporaryDirectory() as tmp:
                tour(browser, base, args.out, Path(tmp))
        browser.close()


if __name__ == "__main__":
    main()
