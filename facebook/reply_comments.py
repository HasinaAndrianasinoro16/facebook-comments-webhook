"""Répond à un commentaire Facebook via l'API Graph directement (version code).

Usage :
    python reply_comment.py <comment_id> "<message>"
    python reply_comment.py 1234567890_9876543210 "Merci pour votre retour !"
"""
import argparse
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv(override=True)

GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v27.0")
PAGE_ACCESS_TOKEN = os.getenv("FACEBOOK_PAGE_TOKEN", "")
GRAPH_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"


def reply_to_comment(comment_id: str, message: str) -> dict:
    """Publie une réponse sous un commentaire. Renvoie la réponse de l'API Graph."""
    if not PAGE_ACCESS_TOKEN:
        raise RuntimeError("FACEBOOK_PAGE_TOKEN est absent du .env")

    url = f"{GRAPH_URL}/{comment_id}/comments"
    headers = {"Authorization": f"Bearer {PAGE_ACCESS_TOKEN}"}
    payload = {"message": message}

    response = httpx.post(url, headers=headers, data=payload, timeout=30)
    data = response.json()

    if response.status_code != 200 or "error" in data:
        error = data.get("error", {})
        raise RuntimeError(
            f"Échec de la réponse ({response.status_code}) : "
            f"code={error.get('code')} message={error.get('message')}"
        )

    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Répond à un commentaire Facebook.")
    parser.add_argument("comment_id", help="Identifiant du commentaire (ex. 1234567890_9876543210)")
    parser.add_argument("message", help="Texte de la réponse")
    args = parser.parse_args()

    try:
        result = reply_to_comment(args.comment_id, args.message)
    except Exception as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    print(f"Réponse publiée : id={result.get('id')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())