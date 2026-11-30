"""Vérifie le token de Page chargé depuis le .env : est-il valide, et quand expire-t-il ?

Utilisation (dans le dossier du projet, à côté de config.py) : python check_token.py
"""

import json
import os
import sys
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import APP_SECRET, GRAPH_API_VERSION, PAGE_ACCESS_TOKEN

APP_ID = os.getenv("FACEBOOK_APP_ID", "1516557266982713")

if not PAGE_ACCESS_TOKEN:
    sys.exit("FACEBOOK_PAGE_TOKEN est vide : rien n'est chargé depuis le .env.")
if not APP_SECRET:
    sys.exit("FACEBOOK_APP_SECRET est vide : impossible de vérifier le token.")

print(f"Token chargé : {len(PAGE_ACCESS_TOKEN)} caractères, se terminant par ...{PAGE_ACCESS_TOKEN[-4:]}")

url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/debug_token?" + urlencode({"input_token": PAGE_ACCESS_TOKEN})
request = Request(url, headers={"Authorization": f"Bearer {APP_ID}|{APP_SECRET}"})

try:
    with urlopen(request, timeout=20) as response:
        data = json.load(response).get("data", {})
except HTTPError as exc:
    try:
        message = json.load(exc).get("error", {}).get("message", "")
    except ValueError:
        message = ""
    sys.exit(f"Erreur Facebook ({exc.code}) : {message or 'réponse inattendue'}")
except URLError as exc:
    sys.exit(f"Impossible de joindre Facebook : {exc.reason}")

expires_at = data.get("expires_at", 0)
if not expires_at:
    expiry = "jamais"
else:
    expiry = f"{datetime.fromtimestamp(expires_at, tz=timezone.utc):%d/%m/%Y à %H:%M} UTC"

print(f"  - valide      : {'oui' if data.get('is_valid') else 'NON'}")
print(f"  - type        : {data.get('type', 'inconnu')}")
print(f"  - expiration  : {expiry}")
if data.get("error", {}).get("message"):
    print(f"  - problème    : {data['error']['message']}")
print(f"  - permissions : {', '.join(data.get('scopes', [])) or 'inconnues'}")

if data.get("is_valid") and not expires_at:
    print("\nLe token est bon. Si le serveur affiche encore des erreurs 190, redémarrez-le (Ctrl+C puis relancer uvicorn).")
elif not data.get("is_valid"):
    print("\nCe token est expiré ou invalide : relancez get_page_token.py et répondez « o » pour l'écrire dans le .env.")
else:
    print("\nLe token est valide mais il expire : utilisez get_page_token.py pour en obtenir un de longue durée.")