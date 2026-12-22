#!/usr/bin/env bash
# Installation et lancement du projet avec Docker (Linux / WSL)
set -e
cd "$(dirname "$0")"

fail() { echo "ERREUR : $1" >&2; exit 1; }

docker compose version >/dev/null 2>&1 || fail "Docker Compose est introuvable."
docker info >/dev/null 2>&1 || fail "Docker ne repond pas (service arrete ou droits manquants)."
[ -f .env ] || fail "Le fichier .env est absent (voir le README)."
grep -q '^\.env' .dockerignore 2>/dev/null || fail ".dockerignore doit contenir la ligne .env"

echo "== Construction et demarrage =="
docker compose up -d --build

echo "== Test du webhook =="
docker compose exec -T webhook python3.11 -c "
import time, urllib.request
for i in range(15):
    try:
        print(urllib.request.urlopen('http://localhost:8000/health', timeout=2).read().decode()); break
    except OSError:
        time.sleep(2)
else:
    raise SystemExit(1)
" || fail "Le webhook ne repond pas : docker compose logs webhook"

echo "== Test Oracle (lire le resultat ci-dessous) =="
docker compose exec -T webhook python3.11 -c "import logging; logging.basicConfig(level=logging.INFO); import db; db.check_connection()"

echo
echo "Webhook   : http://localhost:8000/health"
echo "Streamlit : http://localhost:8501"
if docker compose config --services | grep -qx ngrok; then
    echo "ngrok     : http://localhost:4040"
else
    echo "Pour recevoir les evenements Facebook, lancez aussi : ngrok http 8000"
fi
