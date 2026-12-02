import json
import logging
import threading

from config import DUMP_FILE, FAILED_FILE, MESSAGES_FILE

logger = logging.getLogger("facebook_webhook")

_lock = threading.Lock()
_dump_handle = None


def init_storage() -> None:
    """Crée les dossiers et les fichiers s'ils n'existent pas."""
    for path in (DUMP_FILE, MESSAGES_FILE):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
    FAILED_FILE.parent.mkdir(parents=True, exist_ok=True)


def dump_raw(raw_body: bytes) -> None:
    """Ajoute le corps de la requête, octet pour octet, à la fin du fichier .dmp.

    Le fichier reste ouvert : à plusieurs milliers de requêtes, ouvrir et fermer le fichier
    à chaque fois coûterait cher. Chaque requête est suivie d'un saut de ligne (séparateur).
    """
    global _dump_handle
    with _lock:
        if _dump_handle is None or _dump_handle.closed:
            _dump_handle = DUMP_FILE.open("ab")
        _dump_handle.write(raw_body + b"\n")
        _dump_handle.flush()


def save_messages(records: list[dict]) -> None:
    """Ajoute des lignes au fichier .jsonl, en une seule écriture."""
    if not records:
        return
    text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    with _lock:
        with MESSAGES_FILE.open("a", encoding="utf-8") as file:
            file.write(text)


def spill_events(events: list[dict]) -> None:
    """Met de côté des événements qui n'ont pas pu être écrits en base (ils restent aussi dans le dump)."""
    text = "".join(json.dumps(event, ensure_ascii=False, default=str) + "\n" for event in events)
    with _lock:
        with FAILED_FILE.open("a", encoding="utf-8") as file:
            file.write(text)
    logger.error("%d événement(s) mis de côté dans %s (rejouables avec replay_dump.py)", len(events), FAILED_FILE)


def close_storage() -> None:
    global _dump_handle
    with _lock:
        if _dump_handle is not None:
            _dump_handle.close()
            _dump_handle = None