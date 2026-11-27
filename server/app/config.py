import os
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
DB_URL = os.environ.get("DB_URL", f"sqlite:///{DATA_DIR / 'health.db'}")
INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")
LOCAL_TZ = ZoneInfo(os.environ.get("TZ_NAME", "Europe/Rome"))
HR_MAX = int(os.environ.get("HR_MAX", "190"))
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
# attività più corte di così (sessioni avviate e annullate) restano nel DB ma non compaiono da nessuna parte
MIN_ACTIVITY_S = float(os.environ.get("MIN_ACTIVITY_S", "60"))
# true = dalla rete di casa la dashboard non chiede il token (ingest, import e MCP lo chiedono sempre)
DASHBOARD_NO_TOKEN = os.environ.get("DASHBOARD_NO_TOKEN", "").strip().lower() in ("1", "true", "yes", "on")

# --- pasti: DB alimenti (locale in data/foods.db oppure TiDB) + Gemini ---
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")
FOOD_LLM_MODEL = os.environ.get("FOOD_LLM_MODEL", "gemini-3.5-flash-lite")
# local | tidb; vuoto = locale se data/foods.db esiste, altrimenti TiDB se configurato
FOOD_DB = os.environ.get("FOOD_DB", "").strip().lower()
FOOD_DB_PATH = os.environ.get("FOOD_DB_PATH", "")


def food_db_path() -> Path:
    return Path(FOOD_DB_PATH) if FOOD_DB_PATH else DATA_DIR / "foods.db"


# --- risorse scaricate al primo avvio nel volume data/ (assets.py): URL vuoto = non scaricare ---
AUTO_DOWNLOAD = os.environ.get("AUTO_DOWNLOAD", "true").strip().lower() in ("1", "true", "yes", "on")
FOOD_DB_URL = os.environ.get("FOOD_DB_URL", "").strip()
FOOD_DB_SHA256 = os.environ.get("FOOD_DB_SHA256", "").strip().lower()
EXERCISE_IMAGES_URL = os.environ.get("EXERCISE_IMAGES_URL", "").strip()
EXERCISE_IMAGES_SHA256 = os.environ.get("EXERCISE_IMAGES_SHA256", "").strip().lower()
# solo per scaricare da una release di un repository GitHub privato (token in sola lettura)
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

TIDB_HOST = os.environ.get("TIDB_HOST", "")
TIDB_USER = os.environ.get("TIDB_USER", "")
TIDB_PASSWORD = os.environ.get("TIDB_PASSWORD", "")
TIDB_PORT = int(os.environ.get("TIDB_PORT", "4000"))
TIDB_SHARDS = int(os.environ.get("TIDB_SHARDS", "5"))

# --- server MCP in sola lettura su /mcp: token dedicato, diverso da INGEST_TOKEN ---
MCP_TOKEN = os.environ.get("MCP_TOKEN", "")
# i client MCP possono proporre modifiche (da approvare nella dashboard). Spento: l'MCP resta in sola lettura
MCP_PROPOSALS = os.environ.get("MCP_PROPOSALS", "false").strip().lower() in ("1", "true", "yes", "on")
MCP_PROPOSALS_MAX = int(os.environ.get("MCP_PROPOSALS_MAX", "20"))

# Moduli accesi finché non si sceglie da Impostazioni → Moduli (poi vale la scelta salvata sul server).
# Elenco separato da virgole tra activities, runs, gym, sleep, food; vuoto o "all" = tutti.
MODULES = os.environ.get("MODULES", "")

# --- assistente IA (sezione "Assistente") ---
AGENT_MODEL = os.environ.get("AGENT_MODEL", FOOD_LLM_MODEL)       # modello Gemini di default
AGENT_MODELS_FILE = Path(os.environ.get("AGENT_MODELS_FILE", DATA_DIR / "agent_models.json"))
# report settimanale del coach: modello (id del registro; vuoto = il primo disponibile) e generazione automatica
COACH_MODEL_ID = os.environ.get("COACH_MODEL_ID", "")
COACH_AUTO = os.environ.get("COACH_AUTO", "true").strip().lower() in ("1", "true", "yes", "on")
# report settimanale dell'alimentazione, generato da solo il lunedì mattina (come quello del coach)
NUTRITION_REPORT_AUTO = os.environ.get("NUTRITION_REPORT_AUTO", "true").strip().lower() in ("1", "true", "yes", "on")
# all'avvio assegna il gruppo alimentare (per punteggio e analisi) alle voci dei pasti che non ce l'hanno
FOOD_GROUPS_AUTO = os.environ.get("FOOD_GROUPS_AUTO", "true").strip().lower() in ("1", "true", "yes", "on")
# backup automatico del database: ogni giorno a mezzanotte in data/backups/ (7 giornalieri + 4 settimanali)
BACKUP_AUTO = os.environ.get("BACKUP_AUTO", "true").strip().lower() in ("1", "true", "yes", "on")
BACKUP_DIR = os.environ.get("BACKUP_DIR", "")
