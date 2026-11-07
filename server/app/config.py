import os
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
DB_URL = os.environ.get("DB_URL", f"sqlite:///{DATA_DIR / 'health.db'}")
INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")
LOCAL_TZ = ZoneInfo(os.environ.get("TZ_NAME", "Europe/Rome"))
HR_MAX = int(os.environ.get("HR_MAX", "190"))
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
