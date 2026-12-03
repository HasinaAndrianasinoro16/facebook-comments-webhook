"""Extraction des événements utiles depuis le payload envoyé par Facebook."""

from config import ALLOWED_VERBS, POST_ITEMS
import logging

logger = logging.getLogger("facebook_webhook")


def _normalize(value: dict) -> dict | None:
    """Transforme un événement Facebook en dictionnaire simple. None si l'événement n'est pas utile."""
    verb = value.get("verb")
    if verb not in ALLOWED_VERBS:
        return None
    verb = "edited" if verb == "edit" else verb

    item = value.get("item")
    post_id = value.get("post_id")
    sender = value.get("from") or {}
    
    logger.info("_normalize: item=%s, verb=%s, comment_id=%s, from=%r",
                item, verb, value.get("comment_id"), value.get("from"))

    base = {
        "verb": verb,
        "post_id": str(post_id) if post_id else None,
        "sender_id": sender.get("id"),
        "sender_name": sender.get("name"),
        "created_time": value.get("created_time"),
    }

    if item == "comment" and value.get("comment_id") and post_id:
        return {
            **base,
            "kind": "comment",
            "comment_id": str(value["comment_id"]),
            "parent_id": str(value["parent_id"]) if value.get("parent_id") else str(post_id),
            "message": value.get("message"),
        }

    if item == "reaction" and value.get("comment_id"):      # réaction à un commentaire
        return {
            **base,
            "kind": "reaction",
            "comment_id": str(value["comment_id"]),
            "reaction_type": value.get("reaction_type"),
        }

    if item in POST_ITEMS and post_id:
        return {**base, "kind": "post", "message": value.get("message")}

    return None


def extract_events(payload) -> list[dict]:
    """Liste des événements (commentaires, réactions à un commentaire, publications) d'un payload."""
    events: list[dict] = []
    if not isinstance(payload, dict):
        return events

    entries = payload.get("entry")
    for entry in entries if isinstance(entries, list) else []:
        changes = entry.get("changes") if isinstance(entry, dict) else None
        for change in changes if isinstance(changes, list) else []:
            if not isinstance(change, dict) or change.get("field") != "feed":
                continue
            value = change.get("value")
            event = _normalize(value) if isinstance(value, dict) else None
            if event:
                events.append(event)

    return events