import logging
import re
from contextlib import contextmanager

import oracledb

from config import DB_PASSWORD, DB_POOL_MAX, DB_URL, DB_USERNAME

logger = logging.getLogger("facebook_webhook")

# jdbc:oracle:thin:@//hôte:port/SERVICE   ou   jdbc:oracle:thin:@hôte:port:SID
_JDBC = re.compile(
    r"^jdbc:oracle:thin:@(?://)?(?P<host>[^:/]+):(?P<port>\d+)(?P<sep>[:/])(?P<name>[^?\s]+)$",
    re.IGNORECASE,
)

_pool = None


def parse_db_url(url: str) -> str:
    """Transforme l'URL JDBC du .env en adresse utilisable par python-oracledb."""
    url = url.strip()
    match = _JDBC.match(url)
    if not match:
        return url  # déjà de la forme hôte:port/SERVICE

    host, port, name = match["host"], int(match["port"]), match["name"]
    if match["sep"] == "/":
        return f"{host}:{port}/{name}"          # nom de service
    return oracledb.makedsn(host, port, sid=name)  # ancien format avec SID


def _get_pool():
    global _pool
    if _pool is None:
        _pool = oracledb.create_pool(
            user=DB_USERNAME,
            password=DB_PASSWORD,
            dsn=parse_db_url(DB_URL),
            min=1,
            max=DB_POOL_MAX,
            increment=1,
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