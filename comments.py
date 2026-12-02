import logging

from fastapi.concurrency import run_in_threadpool

from config import DB_ENABLED, SOURCE_NAME, WRITE_JSONL
from db import connection
from extractor import extract_events
from graph import fetch_comment, fetch_post
from repository import write_batch
from storage import save_messages
from utils import to_iso, utc_now_iso

logger = logging.getLogger("facebook_webhook")


async def process_comments(payload: dict) -> None:
    """Traite tous les événements d'un payload : enrichissement, JSONL, puis écriture en base."""
    events = extract_events(payload)
    if not events:
        return

    records = []
    for value in events:
        try:
            records.append(await _enrich(value))
        except Exception:
            logger.exception("Échec du traitement de l'événement %s", value.get("comment_id"))

    if not records:
        return

    # 1. Fichier JSONL (uniquement pour les commentaires, comme avant)
    comment_records = [r for r in records if r["kind"] == "comment"]
    if WRITE_JSONL and comment_records:
        try:
            await run_in_threadpool(save_messages, comment_records)
        except Exception:
            logger.exception("Échec d'écriture du fichier JSONL")

    # 2. Base Oracle
    if DB_ENABLED:
        batch = _records_to_batch(records)
        try:
            await run_in_threadpool(_write_to_db, batch)
        except Exception:
            logger.exception("Échec d'écriture en base pour %d événement(s)", len(records))


def _write_to_db(batch: dict) -> None:
    logger.info("Batch à écrire : events=%s, publications=%s, comments=%s, reactions=%s",
                batch.get("events"),
                len(batch.get("publications", [])),
                len(batch.get("comments", [])),
                len(batch.get("reactions", [])))
    with connection() as conn:
        counts = write_batch(conn, batch)
        conn.commit()
    logger.info("Lot écrit en base : %s", counts)


def _records_to_batch(records: list[dict]) -> dict:
    """Transforme les enregistrements en lignes prêtes pour repository.write_batch."""
    publications: dict = {}
    comments: list = []
    reactions: list = []

    for rec in records:
        post_id = rec.get("post_id")
        deleted = rec.get("event_verb") == "remove"
        kind = rec.get("kind")

        # --- Publication (une seule ligne par post_id) ---
        if post_id:
            info = publications.setdefault(post_id, {
                "id_pub": post_id[:255],
                "source": SOURCE_NAME,
                "descriptions": rec.get("post_message"),
                "deleted": deleted,
            })
            if rec.get("post_message") and not info["descriptions"]:
                info["descriptions"] = rec["post_message"]

        # --- Commentaire ---
        if kind == "comment" and post_id:
            comments.append({
                "id_com": rec["comment_id"][:100],
                "id_pub": post_id[:255],
                "author": _format_author(rec.get("sender_name"), rec.get("sender_id")),
                "contenu": rec.get("message"),
                "deleted": deleted,
            })

        # --- Réaction à un commentaire ---
        elif kind == "reaction" and rec.get("comment_id"):
            author = _format_author(rec.get("sender_name"), rec.get("sender_id"))
            if not author:
                # Sans auteur, impossible de respecter la contrainte (commentaire, auteur)
                continue
            reaction = (rec.get("reaction_type") or "").upper()[:100] or None
            reactions.append({
                "id_com": rec["comment_id"][:100],
                "author": author,
                "reaction": reaction,
                "deleted": deleted,
            })

    return {
        "events": len(records),
        "publications": list(publications.values()),
        "comments": comments,
        "reactions": reactions,
    }


def _format_author(name, sid) -> str | None:
    sid = str(sid) if sid else None
    text = f"{name} ({sid})" if name and sid else (name or sid)
    return text[:100] if text else None


async def _enrich(value: dict) -> dict:
    """Récupère le texte du commentaire et la description de la publication si absents."""
    kind = value.get("kind", "comment")
    verb = value["verb"]
    comment_id = str(value["comment_id"])
    message = value.get("message")
    attachment = None
    post_message = None

    # Pour un commentaire : compléter message/attachment via l'API Graph si absents
    if kind == "comment" and message is None and verb != "remove":
        details = await fetch_comment(comment_id)
        if details:
            message = details.get("message")
            attachment = details.get("attachment")

    # Pour un commentaire : récupérer la description de la publication
    if kind == "comment" and verb != "remove":
        post = await fetch_post(value.get("post_id"))
        if post:
            post_message = post.get("message")

    sender = value.get("from") or {}
    return {
        "kind": kind,
        "comment_id": comment_id,
        "post_id": value.get("post_id"),
        "post_message": post_message,
        "parent_id": value.get("parent_id"),
        "sender_id": sender.get("id"),
        "sender_name": sender.get("name"),
        "message": message,
        "attachment": attachment,
        "reaction_type": value.get("reaction_type"),
        "event_verb": verb,
        "created_time": to_iso(value.get("created_time")),
        "received_at": utc_now_iso(),
    }