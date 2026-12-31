# Facebook Comments Webhook → Oracle

Service FastAPI qui reçoit les événements d'une Page Facebook (commentaires et réactions aux commentaires), conserve la requête brute, complète les informations manquantes via l'API Graph, puis les enregistre dans une base Oracle. Une interface Streamlit permet de consulter les données.

## Fonctionnement

```
Facebook ──POST──> webhook.py ──> vérification de la signature (security.py)
                        │
                        ├──> dump brut (.dmp)                      storage.py
                        └──> tâche de fond                         comments.py
                                ├── extraction des événements      extractor.py
                                ├── texte, auteur, publication     graph.py
                                ├── fichier .jsonl (commentaires)  storage.py
                                └── écriture en base Oracle        db.py + repository.py
```

## Arborescence

```
.
├── api/
│   ├── webhook.py         # Routes /webhook/facebook
│   └── reply.py           # Route POST /api/reply (réponse à un commentaire)
├── db/
│   ├── db.py              # Pool de connexions Oracle
│   └── repository.py      # Requêtes SQL
├── facebook/
│   ├── extractor.py       # Extraction des événements du payload
│   ├── graph.py           # Client de l'API Graph
│   └── security.py        # Verify token et signature HMAC SHA-256
├── services/
│   ├── comments.py        # Traitement des event (enrichissement + écriture)
│   └── processor.py       # Traitement par lots (pas encore branché)
├── test/                  # Tests
├── token/
│   ├── check_token.py     # Vérifie le token de Page
│   └── get_token_api.py   # Obtient un token de Page de longue durée
├── views/
│   └── streamlit_app.py   # Consultation de la base
├── main.py                # Point d'entrée FastAPI
├── storage.py             # Fichiers .dmp et .jsonl
├── config.py              # Lecture du .env
├── utils.py               # Fonctions de date
├── webhook.sql            # Script SQL
├── webhook2.sql           # Script SQL
├── requirements.txt
├── install.bat            # Lancement automatisé (Windows)
├── install.sh             # Lancement automatisé (Linux / WSL)
├── Dockerfile             # Image avec Instant Client 19
├── docker-compose.yml     # Services webhook et views
├── .dockerignore          # Exclut le .env et les données de l'image
└── .env                   # Configuration (à ne pas versionner)
```

## Prérequis

- Python 3.10 ou plus
- Une base Oracle accessible
- Oracle Instant Client (mode Thick, nécessaire pour les anciens vérificateurs de mot de passe)
- Une application Meta et une Page Facebook dont vous êtes administrateur
- Une URL publique en HTTPS (par exemple avec ngrok en développement)

## Installation

```powershell
git clone https://bfm1-cicd.bcm.int/dti-tid-ia/projet-facebook/fbwhook.git
cd fbwhook
```

En cas d'erreur de certificat sous Windows : `git -c http.sslBackend=schannel clone <url>`.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install streamlit pandas   # uniquement pour l'interface de consultation
```

## Base de données

Exécutez le script SQL du projet (`webhook.sql` ou `webhook2.sql`) avec l'utilisateur défini dans `DB_USERNAME`. L'application utilise ces tables :

| Table | Colonnes utilisées |
|---|---|
| `publication` | `id`, `id_pub`, `source`, `descriptions`, `versions`, `created_at`, `updated_at`, `deleted_at` |
| `commentaire` | `id`, `publication_id`, `id_com`, `contenu`, `statut`, `created_by`, `updated_by`, `versions`, `created_at`, `updated_at`, `deleted_at` |
| `reaction` | `id`, `id_commentaire`, `reaction`, `created_by`, `updated_by`, `version`, `created_at`, `updated_at`, `deleted_at` |

`updated_at` est renseigné dès la création, puis à chaque modification. Supprimer un commentaire ou une réaction ne supprime pas la publication.

Les suppressions sont logiques : la ligne est conservée et `deleted_at` est renseigné.

## Configuration

Créez un fichier `.env` à la racine :

```dotenv
# Facebook
FACEBOOK_VERIFY_TOKEN=
FACEBOOK_APP_SECRET=
FACEBOOK_PAGE_TOKEN=
FACEBOOK_APP_ID=
GRAPH_API_VERSION=v27.0

#ngrok
NGROK_AUTHTOKEN=

# Base Oracle
DB_HOST=
DB_PORT=1521
DB_SERVICE_NAME=
DB_USERNAME=
DB_PASSWORD=
DB_POOL_MAX=2
ORACLE_CLIENT_LIB_DIR=C:\Oracle\instantclient_19_29

# Fichiers
DUMP_FILE=data/facebook_webhook.dmp
MESSAGES_FILE=data/facebook_comments.jsonl
FAILED_FILE=data/failed_events.jsonl
WRITE_JSONL=true

# API Graph
GRAPH_CONCURRENCY=2
GRAPH_MAX_PAGES=10

# Autre
SOURCE_NAME=FACEBOOK
```

| Variable | Rôle |
|---|---|
| `FACEBOOK_VERIFY_TOKEN` | **Obligatoire.** Chaîne de votre choix, à recopier dans la console Meta |
| `FACEBOOK_APP_SECRET` | **Obligatoire.** Sert à vérifier la signature des requêtes |
| `FACEBOOK_PAGE_TOKEN` | Token de Page. Sans lui, les textes manquants ne sont pas récupérés |
| `FACEBOOK_APP_ID` | Utilisé par les scripts du dossier `token/` |
| `DB_*` | Connexion Oracle. Sans hôte, service, utilisateur ou mot de passe, la base n'est pas alimentée |
| `DB_URL` | Ancienne alternative à `DB_HOST` / `DB_SERVICE_NAME` (format JDBC accepté) |
| `ORACLE_CLIENT_LIB_DIR` | Dossier de l'Instant Client sous Windows (ignoré sous Linux / Docker) |
| `WRITE_JSONL` | Active le fichier `.jsonl` |
| `SOURCE_NAME` | Valeur de `publication.source` (20 caractères maximum) |

Les variables `QUEUE_MAX_EVENTS`, `BATCH_MAX_EVENTS`, `BATCH_MAX_WAIT_SECONDS`, `DB_RETRIES`, `REPAIR_INTERVAL_SECONDS` et `REPAIR_BATCH_SIZE` sont lues par `config.py`, mais le serveur ne les utilise pas encore.

## Token de Page

1. Dans l'Explorateur de l'API Graph, générez un token **utilisateur** avec les permissions `pages_show_list`, `pages_read_engagement`, `pages_read_user_content` et `pages_manage_metadata`.
2. Depuis la racine du projet :

```powershell
python token\get_token_api.py            # ajouter --visible si le collage échoue
$env:PYTHONPATH="."
python token\check_token.py
```

> `get_token_api.py` contient actuellement un chemin absolu vers le `.env`. Adaptez-le si le projet est déplacé.

## Lancement

```powershell
uvicorn main:app --host 0.0.0.0 --port 8000
```

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/health` | État du service |
| `GET` | `/webhook/facebook` | Vérification de l'URL par Facebook |
| `POST` | `/webhook/facebook` | Réception des événements |

## Configuration dans la console Meta

1. Exposez le serveur en HTTPS, par exemple : `ngrok http 8000`.
2. Dans l'application Meta, ajoutez le produit **Webhooks** et choisissez l'objet **Page**.
3. URL de rappel : `https://<votre-domaine>/webhook/facebook`. Verify token : la valeur de `FACEBOOK_VERIFY_TOKEN`.
4. Abonnez-vous au champ **`feed`**.
5. Abonnez la Page à l'application (`POST /{page-id}/subscribed_apps?subscribed_fields=feed`).

## Interface de consultation

```powershell
streamlit run views/streamlit_app.py
```

Elle affiche les compteurs, les publications, les commentaires et la répartition des réactions, avec des filtres.

## Démarrage rapide

Une fois Docker installé et le `.env` créé, à la racine du projet :

```powershell
.\install.bat      # Windows
```

```bash
bash install.sh    # Linux / WSL
```

Le script construit et démarre les conteneurs, puis teste le webhook et Oracle. Lisez le message Oracle : le script continue même si la connexion échoue.

## Lancement avec Docker

Docker Engine (par exemple dans WSL 2) avec le plugin Compose suffit, et le `.env` doit être à la racine.

```bash
docker compose up -d --build     # construire et démarrer
docker compose logs -f webhook   # suivre les logs
docker compose down              # arrêter
```

- Webhook : `http://localhost:8000/health`
- Interface Streamlit : `http://localhost:8501` (sans authentification)
- Les fichiers de données restent dans `./data`.

Le conteneur reçoit les variables du `.env` via `env_file`. Le fichier lui-même ne doit pas être dans l'image : vérifiez que `.dockerignore` (avec le point) contient `.env`.

Tester la connexion Oracle depuis le conteneur :

```bash
docker compose exec webhook python3.11 -c "import logging; logging.basicConfig(level=logging.INFO); import db; db.check_connection()"
```

Si la base est dans une VM VirtualBox et reste injoignable depuis WSL (Windows 11 22H2 ou plus), ajoutez `networkingMode=mirrored` sous `[wsl2]` dans `.wslconfig`, puis lancez `wsl --shutdown`.

## ngrok (tests avec Facebook)

Facebook ne peut pas joindre `localhost`. ngrok fournit l'adresse HTTPS publique et **n'est pas inclus dans l'application**. Sur un réseau d'entreprise, demandez d'abord l'accord de l'équipe sécurité. Créez un compte sur ngrok.com pour obtenir un authtoken, puis choisissez une option.

**Option A : installé sur Windows**

```powershell
winget install ngrok.ngrok
ngrok config add-authtoken VOTRE_AUTHTOKEN
ngrok http 8000      # laisser ce terminal ouvert
```

**Option B : dans Docker.** Ajoutez `NGROK_AUTHTOKEN=` dans le `.env`, et ce service sous `services:` dans `docker-compose.yml` :

```yaml
  ngrok:
    image: ngrok/ngrok:latest
    command: http webhook:8000
    environment:
      NGROK_AUTHTOKEN: ${NGROK_AUTHTOKEN}
    ports:
      - "4040:4040"
    depends_on:
      - webhook
    restart: unless-stopped
```

L'adresse publique et les requêtes reçues sont visibles sur `http://localhost:4040`. L'URL de rappel Meta est `https://<adresse-ngrok>/webhook/facebook`.

## Dépannage

| Symptôme | Piste |
|---|---|
| Aucun `POST` dans les logs | ngrok arrêté, URL de rappel ancienne, champ `feed` ou Page non abonnés |
| Les commentaires du public n'arrivent pas | Application Meta encore en mode développement |
| `403 Verification failed` | Le verify token diffère entre Meta et le `.env` |
| `401 Invalid Facebook signature` | `FACEBOOK_APP_SECRET` incorrect |
| Erreur Graph code 190 | Token expiré : en générer un nouveau et redémarrer le serveur |
| `DPY-3015` | Mode Thick inactif. Windows : vérifier `ORACLE_CLIENT_LIB_DIR`. Docker : vérifier `db.py` et que `.env` est exclu par `.dockerignore`, puis reconstruire |
| Commentaire sans texte | Vérifier le token de Page et ses permissions |

## Limites connues

- Un échec d'écriture en base est seulement journalisé, sans nouvelle tentative. La requête reste dans le fichier `.dmp`.

## Sécurité

- Ne versionnez ni `.env` ni le dossier `data/` (les dumps contiennent des données personnelles).
- Ne partagez jamais un token ou l'App Secret.