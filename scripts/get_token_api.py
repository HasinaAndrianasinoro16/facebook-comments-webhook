"""Obtient un token de Page Facebook de longue durée et l'écrit dans le .env.

Étapes :
  1. Vous collez un token utilisateur COURT (copié depuis l'Explorateur de l'API Graph).
  2. Le script l'échange contre un token utilisateur de longue durée.
  3. Avec ce token, il liste vos Pages et récupère le token de la Page choisie.
  4. Il vérifie ce token (valide ? expire quand ?) puis propose de l'écrire dans le .env.

Utilisation : python get_page_token.py            (le token collé reste invisible)
              python get_page_token.py --visible  (si le collage ne fonctionne pas)
Le .env est cherché dans le dossier courant, puis dans le dossier du script, puis son parent.
"""

import json
import os
import sys
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENV_KEY = "FACEBOOK_PAGE_TOKEN"
DEFAULT_APP_ID = "1516557266982713"

# Valeur déjà présente dans la session du terminal : elle l'emporte sur le .env
SESSION_VALUE = os.environ.get(ENV_KEY)


def locate_env_file() -> Path:
    here = Path(__file__).resolve().parent
    for folder in (Path.cwd(), here, here.parent):
        if (folder / "D:\my work\BFM\POC FACEBOOK\.env").exists():
            return folder / "D:\my work\BFM\POC FACEBOOK\.env"
    return Path.cwd() / "D:\my work\BFM\POC FACEBOOK\.env"


ENV_FILE = locate_env_file()

try:
    from dotenv import load_dotenv
    load_dotenv(ENV_FILE)
except ImportError:  # python-dotenv absent : on demandera les valeurs au clavier
    pass

GRAPH_VERSION = os.getenv("GRAPH_API_VERSION", "v27.0")
GRAPH_URL = f"https://graph.facebook.com/{GRAPH_VERSION}"


def graph_get(path: str, params: dict | None = None, token: str | None = None) -> dict:
    """GET sur l'API Graph. Arrête le script avec un message clair en cas d'erreur."""
    url = f"{GRAPH_URL}/{path}"
    if params:
        url += "?" + urlencode(params)

    headers = {"Authorization": f"Bearer {token}"} if token else {}

    try:
        with urlopen(Request(url, headers=headers), timeout=20) as response:
            return json.load(response)

    except HTTPError as exc:
        try:
            message = json.load(exc).get("error", {}).get("message", "")
        except ValueError:
            message = ""
        sys.exit(f"Erreur Facebook ({exc.code}) : {message or 'réponse inattendue'}")

    except URLError as exc:
        sys.exit(f"Impossible de joindre Facebook : {exc.reason}")


def write_env_value(path: Path, key: str, value: str) -> int:
    """Remplace la ligne KEY=valeur du .env et supprime ses doublons.

    Renvoie le nombre de doublons supprimés. Les autres lignes ne sont pas touchées.
    (python-dotenv garde la DERNIÈRE ligne en cas de doublon : un ancien doublon
    resterait donc actif et masquerait le nouveau token.)
    """
    text = ""
    if path.exists():
        # newline="" : on garde les fins de ligne d'origine (Windows ou Unix)
        with path.open("r", encoding="utf-8", newline="") as file:
            text = file.read()

    newline = "\r\n" if "\r\n" in text else "\n"
    result, found, removed = [], False, 0

    for line in text.splitlines():
        if line.strip().startswith(f"{key}="):
            if found:
                removed += 1
                continue
            result.append(f"{key}={value}")
            found = True
        else:
            result.append(line)

    if not found:
        result.append(f"{key}={value}")

    with path.open("w", encoding="utf-8", newline="") as file:
        file.write(newline.join(result) + newline)

    return removed


def describe_expiry(expires_at: int) -> str:
    if not expires_at:
        return "jamais (token de longue durée)"
    date = datetime.fromtimestamp(expires_at, tz=timezone.utc)
    return f"le {date:%d/%m/%Y à %H:%M} UTC"


def ask_secret(prompt: str) -> str:
    return (input(prompt) if "--visible" in sys.argv else getpass(prompt)).strip()


def main() -> None:
    print(f"Fichier .env utilisé : {ENV_FILE.resolve()}")

    app_id = os.getenv("FACEBOOK_APP_ID") or input(f"Identifiant de l'application [{DEFAULT_APP_ID}] : ").strip() or DEFAULT_APP_ID
    app_secret = os.getenv("FACEBOOK_APP_SECRET") or ask_secret("App Secret (rien ne s'affiche) : ")
    if not app_secret:
        sys.exit("App Secret manquant (FACEBOOK_APP_SECRET dans le .env).")

    print("\nCollez le token utilisateur COURT copié depuis l'Explorateur de l'API Graph")
    print("(rien ne s'affiche quand vous collez : c'est normal, puis appuyez sur Entrée).")
    short_token = ask_secret("Token court : ")
    if not short_token:
        sys.exit("Aucun token fourni.")

    # 1. Token utilisateur de longue durée
    exchange = graph_get("oauth/access_token", {
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_token,
    })
    long_user_token = exchange.get("access_token")
    if not long_user_token:
        sys.exit("L'échange n'a pas renvoyé de token de longue durée.")
    days = exchange.get("expires_in", 0) // 86400
    print(f"\nToken utilisateur de longue durée obtenu (valable environ {days} jour(s)).")

    # 2. Pages gérées par l'utilisateur
    pages = graph_get("me/accounts", {"fields": "id,name,access_token", "limit": 100}, token=long_user_token).get("data", [])
    if not pages:
        sys.exit("Aucune Page trouvée. Le token court avait-il la permission pages_show_list, et la Page était-elle cochée ?")

    print("\nPages trouvées :")
    for number, page in enumerate(pages, 1):
        print(f"  {number}. {page.get('name')} (id {page.get('id')})")

    choice = 1
    if len(pages) > 1:
        raw = input("Numéro de la Page à utiliser : ").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= len(pages):
            sys.exit("Choix invalide.")
        choice = int(raw)

    page = pages[choice - 1]
    page_token = page.get("access_token")
    if not page_token:
        sys.exit("Facebook n'a pas renvoyé de token pour cette Page.")

    # 3. Vérification du token de Page
    info = graph_get("debug_token", {"input_token": page_token}, token=f"{app_id}|{app_secret}").get("data", {})
    print(f"\nVérification du token de la Page « {page.get('name')} » :")
    print(f"  - valide      : {'oui' if info.get('is_valid') else 'NON'}")
    print(f"  - type        : {info.get('type', 'inconnu')}")
    print(f"  - expiration  : {describe_expiry(info.get('expires_at', 0))}")
    print(f"  - permissions : {', '.join(info.get('scopes', [])) or 'inconnues'}")
    print(f"  - fin du token: ...{page_token[-4:]}")

    if not info.get("is_valid"):
        sys.exit("Le token n'est pas valide : il n'a pas été enregistré.")

    # 4. Enregistrement dans le .env
    if info.get("expires_at", 0):
        print("\n/!\\ Ce token N'EST PAS de longue durée : il expire à la date ci-dessus.")
        print("    Vérifiez que vous avez collé le token de « Token utilisateur » (et non celui de la Page).")
        confirmed = input("L'écrire quand même dans le .env ? Tapez « oui » pour confirmer [non] : ").strip().lower() == "oui"
    else:
        confirmed = input(f"\nÉcrire ce token dans {ENV_FILE.resolve()} (clé {ENV_KEY}) ? [o/N] : ").strip().lower() in ("o", "oui", "y", "yes")

    if confirmed:
        removed = write_env_value(ENV_FILE, ENV_KEY, page_token)
        print(f"{ENV_KEY} mis à jour (token se terminant par ...{page_token[-4:]}).")
        if removed:
            print(f"{removed} ancienne(s) ligne(s) en double supprimée(s) : elles masquaient le nouveau token.")
        if SESSION_VALUE and SESSION_VALUE != page_token:
            print(f"\n/!\\ Une variable {ENV_KEY} est définie dans ce terminal : elle REMPLACE le .env.")
            print(f"    Supprimez-la : Remove-Item Env:{ENV_KEY}   (ou fermez puis rouvrez le terminal).")
        print("Redémarrez le serveur (Ctrl+C puis uvicorn) pour prendre en compte le nouveau token.")
    else:
        print("\nRien n'a été écrit.")
        if input("Afficher le token à l'écran pour le copier à la main ? [o/N] : ").strip().lower() in ("o", "oui"):
            print(f"\n{page_token}\n\n(Ne collez jamais cette valeur dans une discussion ou une capture d'écran.)")


if __name__ == "__main__":
    main()