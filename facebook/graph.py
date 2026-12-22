import asyncio
import logging
import random
import time

import httpx

from config import GRAPH_API_VERSION, GRAPH_CONCURRENCY, GRAPH_MAX_PAGES, PAGE_ACCESS_TOKEN

logger = logging.getLogger("facebook_webhook")

GRAPH_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"
POST_FIELDS = "message"
COMMENT_FIELDS = "message,attachment,from"

# Erreurs temporaires et limites de débit : on réessaie. Jeton refusé : inutile de réessayer.
TRANSIENT_CODES = {1, 2, 4, 17, 32, 341, 368, 613}
AUTH_CODES = {102, 190}
MAX_ATTEMPTS = 4
AUTH_PAUSE_SECONDS = 30          # après un jeton refusé, on cesse d'interroger Facebook quelques secondes
MAX_DIRECT_FALLBACK = 200        # lectures « une par une » autorisées par lot (le reste sera repris plus tard)

_client: httpx.AsyncClient | None = None
_semaphore: asyncio.Semaphore | None = None
_auth_blocked_until = 0.0


def _ensure():
    """Client HTTP partagé (connexions réutilisées) et limite d'appels simultanés."""
    global _client, _semaphore
    if _client is None:
        _client = httpx.AsyncClient(timeout=15, limits=httpx.Limits(max_connections=GRAPH_CONCURRENCY * 2))
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(GRAPH_CONCURRENCY)
    return _client, _semaphore


async def close_client() -> None:
    global _client, _semaphore
    if _client is not None:
        await _client.aclose()
    _client, _semaphore = None, None


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _auth_failed(message) -> None:
    global _auth_blocked_until
    _auth_blocked_until = time.monotonic() + AUTH_PAUSE_SECONDS
    logger.error(
        "Token de la Page refusé par Facebook (%s). Générez-en un nouveau (FACEBOOK_PAGE_TOKEN) puis "
        "redémarrez le serveur : les textes manquants seront alors complétés automatiquement.",
        message,
    )


async def _get(path: str, params: dict, quiet: bool = False) -> dict | None:
    """GET sur l'API Graph avec nouvelles tentatives. Renvoie None en cas d'échec."""
    if not PAGE_ACCESS_TOKEN or time.monotonic() < _auth_blocked_until:
        return None

    client, semaphore = _ensure()
    headers = {"Authorization": f"Bearer {PAGE_ACCESS_TOKEN}"}  # jamais dans l'URL, donc jamais dans les logs

    for attempt in range(1, MAX_ATTEMPTS + 1):
        code = message = None
        try:
            async with semaphore:
                response = await client.get(f"{GRAPH_URL}/{path}", params=params, headers=headers)
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            message, retry = type(exc).__name__, True
        else:
            if response.status_code == 200 and isinstance(data, dict) and "error" not in data:
                return data
            error = data.get("error", {}) if isinstance(data, dict) else {}
            code, message = error.get("code"), error.get("message")
            retry = code in TRANSIENT_CODES or response.status_code >= 500 or response.status_code == 429

        if code in AUTH_CODES:
            _auth_failed(message)
            return None

        if not retry or attempt == MAX_ATTEMPTS:
            level = logging.INFO if quiet else logging.WARNING
            logger.log(level, "Graph API : erreur %s (code %s) pour %s", message, code, path)
            return None

        delay = min(30.0, 2.0 ** attempt) + random.random()
        logger.info("Graph API : nouvel essai dans %.0f s (code %s, %s)", delay, code, path)
        await _sleep(delay)

    return None


async def fetch_comment(comment_id: str) -> dict | None:
    """Lecture directe d'un commentaire (Facebook la refuse parfois : c'est le dernier recours)."""
    return await _get(comment_id, {"fields": COMMENT_FIELDS}, quiet=True)


async def fetch_from_parent(parent_id: str, wanted: set) -> dict:
    """Cherche des commentaires dans la liste des commentaires de leur parent (publication ou commentaire)."""
    found: dict = {}
    params = {"fields": f"id,{COMMENT_FIELDS}", "limit": 100, "order": "reverse_chronological"}
    after = None

    for _ in range(GRAPH_MAX_PAGES):
        page_params = dict(params, **({"after": after} if after else {}))
        data = await _get(f"{parent_id}/comments", page_params, quiet=True)

        if data is None and "order" in params:
            params.pop("order")      # certaines versions refusent le tri : on réessaie sans
            continue
        if data is None:
            break

        for item in data.get("data", []):
            if item.get("id") in wanted:
                found[item["id"]] = item
        if wanted <= found.keys():
            break

        paging = data.get("paging", {})
        after = paging.get("cursors", {}).get("after")
        if not after or not paging.get("next"):
            break

    return found


async def resolve_comments(wanted_by_parent: dict) -> dict:
    """Renvoie {id_commentaire: données} pour les commentaires demandés ({parent: {ids}})."""
    results: dict = {}

    async def read_parent(parent_id, ids):
        results.update(await fetch_from_parent(parent_id, ids))

    await asyncio.gather(*(read_parent(parent, ids) for parent, ids in wanted_by_parent.items()))

    missing = [cid for ids in wanted_by_parent.values() for cid in ids if cid not in results]
    if missing:
        direct = missing[:MAX_DIRECT_FALLBACK]
        details = await asyncio.gather(*(fetch_comment(cid) for cid in direct))
        results.update({cid: d for cid, d in zip(direct, details) if d})
        left = [cid for cid in missing if cid not in results]
        if left:
            logger.warning("%d commentaire(s) sans texte pour l'instant (repris automatiquement plus tard)", len(left))

    return results


async def fetch_post(post_id: str | None) -> dict | None:
    """Description (message) d'une publication. Accès direct, puis liste des publications de la Page."""
    if not post_id:
        return None

    details = await _get(post_id, {"fields": POST_FIELDS}, quiet=True)
    if details is None and "_" in post_id:
        page_id = post_id.split("_", 1)[0]
        data = await _get(f"{page_id}/posts", {"fields": f"id,{POST_FIELDS}", "limit": 100}, quiet=True)
        for item in (data or {}).get("data", []):
            if item.get("id") == post_id:
                return item
        if data is not None:
            logger.warning("Publication %s introuvable dans %s/posts", post_id, page_id)
    return details

async def reply_to_comment(comment_id: str, message: str) -> dict:
    """Publie une réponse sous un commentaire. Renvoie {'id': ...}."""
    if not PAGE_ACCESS_TOKEN:
        raise RuntimeError("FACEBOOK_PAGE_TOKEN absent")

    client, semaphore = _ensure()
    headers = {"Authorization": f"Bearer {PAGE_ACCESS_TOKEN}"}

    async with semaphore:
        response = await client.post(
            f"{GRAPH_URL}/{comment_id}/comments",
            data={"message": message},
            headers=headers,
        )

    data = response.json()
    if response.status_code != 200 or "error" in data:
        error = data.get("error", {})
        raise RuntimeError(
            f"code={error.get('code')} message={error.get('message')}"
        )
    return data