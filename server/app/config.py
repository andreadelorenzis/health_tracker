import os
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
DB_URL = os.environ.get("DB_URL", f"sqlite:///{DATA_DIR / 'health.db'}")
INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")
LOCAL_TZ = ZoneInfo(os.environ.get("TZ_NAME", "Europe/Rome"))
HR_MAX = int(os.environ.get("HR_MAX", "190"))
WEB_DIR = Path(__file__).resolve().parents[1] / "web"

# --- pasti: catalogo alimenti su TiDB (shard db1..dbN) + Gemini ---
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")
FOOD_LLM_MODEL = os.environ.get("FOOD_LLM_MODEL", "gemini-3.1-flash-lite")
TIDB_HOST = os.environ.get("TIDB_HOST", "")
TIDB_USER = os.environ.get("TIDB_USER", "")
TIDB_PASSWORD = os.environ.get("TIDB_PASSWORD", "")
TIDB_PORT = int(os.environ.get("TIDB_PORT", "4000"))
TIDB_SHARDS = int(os.environ.get("TIDB_SHARDS", "5"))

# --- assistente IA (sezione "Assistente") ---
AGENT_MODEL = os.environ.get("AGENT_MODEL", FOOD_LLM_MODEL)       # modello Gemini di default
AGENT_MODELS_FILE = Path(os.environ.get("AGENT_MODELS_FILE", DATA_DIR / "agent_models.json"))
