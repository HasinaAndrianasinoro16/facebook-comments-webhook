import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)


def _number(name: str, default, cast=int):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return cast(raw)
    except ValueError:
        raise RuntimeError(f"{name} doit être un nombre (valeur reçue : {raw!r})") from None


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    return default if not raw else raw in ("1", "true", "vrai", "oui", "yes", "on")


# --- Facebook -------------------------------------------------------------------------
VERIFY_TOKEN = os.getenv("FACEBOOK_VERIFY_TOKEN", "")
APP_SECRET = os.getenv("FACEBOOK_APP_SECRET", "")
PAGE_ACCESS_TOKEN = os.getenv("FACEBOOK_PAGE_TOKEN", "")
GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v27.0")

# Auteurs dont les commentaires ne doivent pas être enregistrés en base
IGNORED_AUTHORS = {
    name.strip().lower()
    for name in os.getenv("IGNORED_AUTHORS", "webhook").split(",")
    if name.strip()
}

# --- Base de données Oracle (mêmes variables que l'autre application) ------------------
DB_HOST = os.getenv("DB_HOST", "").strip()
DB_PORT = os.getenv("DB_PORT", "1521").strip()
DB_SERVICE_NAME = os.getenv("DB_SERVICE_NAME", "").strip()

DB_USERNAME = os.getenv("DB_USERNAME", "")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# DSN reconstruit : "hôte:port/service" (format accepté par python-oracledb)
if DB_HOST and DB_SERVICE_NAME:
    DB_URL = f"{DB_HOST}:{DB_PORT}/{DB_SERVICE_NAME}"
else:
    # Compatibilité avec l'ancienne variable DB_URL (format JDBC accepté aussi)
    DB_URL = os.getenv("DB_URL", "")

DB_ENABLED = bool(DB_URL and DB_USERNAME and DB_PASSWORD)
DB_POOL_MAX = _number("DB_POOL_MAX", 4)

# Valeur de la colonne publication.source (20 caractères maximum)
SOURCE_NAME = os.getenv("SOURCE_NAME", "FACEBOOK").strip()[:20] or "FACEBOOK"

# --- Fichiers ---------------------------------------------------------------------------
DUMP_FILE = Path(os.getenv("DUMP_FILE", "data/facebook_webhook.dmp"))
MESSAGES_FILE = Path(os.getenv("MESSAGES_FILE", "data/facebook_comments.jsonl"))
FAILED_FILE = Path(os.getenv("FAILED_FILE", "data/failed_events.jsonl"))
WRITE_JSONL = _flag("WRITE_JSONL", True)

# --- Gestion des rafales ----------------------------------------------------------------
# Nombre maximal d'événements en attente ; au-delà, le serveur répond 503 et Facebook réessaie
QUEUE_MAX_EVENTS = _number("QUEUE_MAX_EVENTS", 50000)
# Un lot est écrit dès qu'il atteint cette taille, ou après ce délai
BATCH_MAX_EVENTS = _number("BATCH_MAX_EVENTS", 500)
BATCH_MAX_WAIT_SECONDS = _number("BATCH_MAX_WAIT_SECONDS", 1.0, float)
# Appels simultanés à l'API Graph et nombre de pages lues par publication
GRAPH_CONCURRENCY = _number("GRAPH_CONCURRENCY", 5)
GRAPH_MAX_PAGES = _number("GRAPH_MAX_PAGES", 10)
# Tentatives d'écriture en base avant de mettre un lot de côté
DB_RETRIES = _number("DB_RETRIES", 5)
# Reprise automatique des commentaires sans texte (0 = désactivée)
REPAIR_INTERVAL_SECONDS = _number("REPAIR_INTERVAL_SECONDS", 300)
REPAIR_BATCH_SIZE = _number("REPAIR_BATCH_SIZE", 200)

# --- Événements pris en compte ------------------------------------------------------------
ALLOWED_VERBS = {"add", "edited", "edit", "remove"}
POST_ITEMS = {"status", "photo", "video", "post", "share", "link", "album"}


def validate_config() -> None:
    """Vérifie la configuration au démarrage."""
    required = {
        "FACEBOOK_VERIFY_TOKEN": VERIFY_TOKEN,
        "FACEBOOK_APP_SECRET": APP_SECRET,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(f"Variables d'environnement manquantes : {', '.join(missing)}")

    log = logging.getLogger("facebook_webhook")
    if not PAGE_ACCESS_TOKEN:
        log.warning("FACEBOOK_PAGE_TOKEN absent : le texte des commentaires ne sera pas récupéré.")
    if not DB_ENABLED:
        log.warning("DB_HOST/DB_SERVICE_NAME, DB_USERNAME ou DB_PASSWORD absent : la base de données n'est pas alimentée.")