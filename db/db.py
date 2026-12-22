import logging
import re
from contextlib import contextmanager

import oracledb
oracledb.defaults.fetch_lobs = False

from config import (
    DB_HOST,
    DB_PASSWORD,
    DB_POOL_MAX,
    DB_PORT,
    DB_SERVICE_NAME,
    DB_URL,
    DB_USERNAME,
)

logger = logging.getLogger("facebook_webhook")

# --- Activation du mode Thick pour supporter les anciens vérificateurs de mot de passe ---
# Décommentez et ajustez le chemin si nécessaire.
# Vous pouvez aussi utiliser la variable d'environnement ORACLE_CLIENT_LIB_DIR.
import os
# Sous Linux (Docker), les bibliothèques sont déjà dans le chemin système : on passe None
INSTANT_CLIENT_DIR = (
    os.getenv("ORACLE_CLIENT_LIB_DIR") or r"C:\Oracle\instantclient_19_29"
    if os.name == "nt" else None
)

try:
    oracledb.init_oracle_client(lib_dir=INSTANT_CLIENT_DIR)
    logger.info("Mode Thick activé avec les bibliothèques clientes Oracle.")
except Exception as e:
    logger.warning(
        "Impossible d'activer le mode Thick (%s). "
        "Le mode Thin sera utilisé et risque d'échouer avec DPY-3015.", e
    )
# ------------------------------------------------------------------------------------------

# jdbc:oracle:thin:@//hôte:port/SERVICE   ou   jdbc:oracle:thin:@hôte:port:SID
_JDBC = re.compile(
    r"^jdbc:oracle:thin:@(?://)?(?P<host>[^:/]+):(?P<port>\d+)(?P<sep>[:/])(?P<name>[^?\s]+)$",
    re.IGNORECASE,
)

_pool = None


def _build_dsn() -> str:
    """Construit le DSN à partir des variables DB_HOST/DB_PORT/DB_SERVICE_NAME."""
    if DB_HOST and DB_SERVICE_NAME:
        return oracledb.makedsn(
            DB_HOST,
            int(DB_PORT),
            service_name=DB_SERVICE_NAME,
        )
    return parse_db_url(DB_URL)


def parse_db_url(url: str) -> str:
    """Transforme l'URL JDBC du .env en adresse utilisable par python-oracledb."""
    url = url.strip()
    match = _JDBC.match(url)
    if not match:
        return url
    host, port, name = match["host"], int(match["port"]), match["name"]
    if match["sep"] == "/":
        return f"{host}:{port}/{name}"
    return oracledb.makedsn(host, port, sid=name)


def _get_pool():
    global _pool
    if _pool is None:
        _pool = oracledb.create_pool(
            user=DB_USERNAME,
            password=DB_PASSWORD,
            dsn=_build_dsn(),
            min=1,
            max=DB_POOL_MAX,
            increment=1,
            ping_interval=30,     # Vérifie la connexion si inactive depuis 30s
            ping_timeout=5000,
        )
    return _pool


@contextmanager
def connection():
    """Emprunte une connexion au pool et la rend à la fin."""
    conn = _get_pool().acquire()
    try:
        yield conn
    finally:
        conn.close()


def check_connection() -> None:
    """Teste la connexion au démarrage (n'arrête pas l'application en cas d'échec)."""
    try:
        with connection() as conn:
            logger.info("Connexion Oracle réussie (version %s)", conn.version)
    except Exception as exc:
        logger.error("Connexion Oracle impossible : %s. Les lots seront retentés puis mis de côté.", exc)


def close_pool() -> None:
    global _pool
    if _pool is not None:
        try:
            _pool.close(force=True)
        except Exception:
            pass
        _pool = None