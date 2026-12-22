import asyncio
import logging
import time

import facebook.graph as graph
from config import SOURCE_NAME
from utils import to_iso, utc_now_iso

logger = logging.getLogger("facebook_webhook")

POST_CACHE_TTL = 3600       # une description connue est gardée 1 heure
POST_RETRY_TTL = 300        # une description introuvable est redemandée après 5 minutes
_post_cache: dict[str, tuple[float, str | None]] = {}


def format_author(sender_id, sender_name) -> str | None:
    """Texte stocké dans created_by / updated_by (100 caractères maximum)."""
    sender_id = str(sender_id) if sender_id else None
    text = f"{sender_name} ({sender_id})" if sender_name and sender_id else (sender_name or sender_id)
    return text[:100] if text else None


def _collapse_comments(events: list[dict]) -> dict:
    """Un seul état final par commentaire : une suppression l'emporte, sinon la dernière version."""
    final: dict = {}
    for ev in events:
        if ev["kind"] != "comment":
            continue
        cid, previous = ev["comment_id"], final.get(cid)

        if previous and previous["deleted"]:
            continue                                   # un commentaire supprimé le reste
        if ev["verb"] == "remove":
            final[cid] = {**(previous or ev), "deleted": True}
            continue

        merged = {**(previous or {}), **{k: v for k, v in ev.items() if v is not None}}
        merged["deleted"] = False
        final[cid] = merged
    return final


def _collapse_reactions(events: list[dict]) -> list[dict]:
    """Une réaction par (commentaire, auteur) : la dernière l'emporte."""
    final: dict = {}
    for ev in events:
        if ev["kind"] != "reaction":
            continue
        author = format_author(ev.get("sender_id"), ev.get("sender_name"))
        if not author:
            continue
        reaction = (ev.get("reaction_type") or "").upper()[:100] or None
        final[(ev["comment_id"], author)] = {
            "id_com": ev["comment_id"][:100],
            "author": author,
            "reaction": reaction,
            "deleted": ev["verb"] == "remove",
        }
    return list(final.values())


async def _description(post_id: str) -> str | None:
    """Description d'une publication (mémorisée pour ne pas la redemander à chaque lot)."""
    cached = _post_cache.get(post_id)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    details = await graph.fetch_post(post_id)
    description = (details or {}).get("message") or None
    ttl = POST_CACHE_TTL if details is not None else POST_RETRY_TTL
    _remember_post(post_id, description, ttl)
    return description


def _remember_post(post_id: str, description: str | None, ttl: int = POST_CACHE_TTL) -> None:
    if len(_post_cache) > 5000:
        now = time.monotonic()
        for key in [k for k, (expiry, _) in _post_cache.items() if expiry <= now]:
            del _post_cache[key]
    _post_cache[post_id] = (time.monotonic() + ttl, description)


async def build_batch(events: list[dict]) -> dict:
    """Transforme des événements en lignes prêtes à écrire : publications, commentaires, réactions."""
    comments = _collapse_comments(events)

    # 1. Texte des commentaires : un appel par groupe de 100, pas un appel par commentaire
    wanted: dict = {}
    for cid, ev in comments.items():
        if not ev["deleted"] and ev.get("message") is None:
            wanted.setdefault(ev["parent_id"], set()).add(cid)
    details = await graph.resolve_comments(wanted) if wanted else {}

    # 2. Publications : celles citées par un événement de publication, et celles des commentaires
    posts: dict = {}
    for ev in events:
        if ev["kind"] != "post":
            continue
        info = posts.setdefault(ev["post_id"], {"description": None, "deleted": False})
        if ev["verb"] == "remove":
            info["deleted"] = True
        elif ev.get("message"):
            info["description"] = ev["message"]
            _remember_post(ev["post_id"], ev["message"])
    for ev in comments.values():
        if not ev["deleted"]:
            posts.setdefault(ev["post_id"], {"description": None, "deleted": False})

    to_resolve = [pid for pid, info in posts.items() if not info["deleted"] and info["description"] is None]
    for pid, description in zip(to_resolve, await asyncio.gather(*(_description(p) for p in to_resolve))):
        posts[pid]["description"] = description

    # 3. Lignes pour la base
    publications = [
        {"id_pub": pid[:255], "source": SOURCE_NAME, "descriptions": info["description"], "deleted": info["deleted"]}
        for pid, info in posts.items()
    ]

    comment_rows = []
    for cid, ev in comments.items():
        message = ev.get("message")
        if message is None:
            message = (details.get(cid) or {}).get("message")
        comment_rows.append({
            "id_com": cid[:100],
            "id_pub": ev["post_id"][:255],
            "author": format_author(ev.get("sender_id"), ev.get("sender_name")),
            "contenu": message or None,
            "deleted": ev["deleted"],
        })

    # 4. Lignes du fichier .jsonl : un enregistrement par événement d'origine
    records = []
    for ev in events:
        if ev["kind"] != "comment":
            continue
        detail = details.get(ev["comment_id"]) or {}
        message = ev.get("message") if ev.get("message") is not None else detail.get("message")
        records.append({
            "comment_id": ev["comment_id"],
            "post_id": ev["post_id"],
            "post_message": (posts.get(ev["post_id"]) or {}).get("description"),
            "parent_id": ev["parent_id"],
            "sender_id": ev.get("sender_id"),
            "sender_name": ev.get("sender_name"),
            "message": message,
            "attachment": detail.get("attachment"),
            "event_verb": ev["verb"],
            "created_time": to_iso(ev.get("created_time")),
            "received_at": utc_now_iso(),
        })

    return {
        "events": len(events),
        "publications": publications,
        "comments": comment_rows,
        "reactions": _collapse_reactions(events),
        "records": records,
    }