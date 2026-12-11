@echo off
rem Installation et lancement du projet avec Docker (Windows)
cd /d "%~dp0"

docker compose version >nul 2>&1 || (set "MSG=Docker Compose est introuvable." & goto :fail)
docker info >nul 2>&1 || (set "MSG=Docker ne repond pas." & goto :fail)
if not exist .env (set "MSG=Le fichier .env est absent, voir le README." & goto :fail)
findstr /b /c:".env" .dockerignore >nul 2>&1 || (set "MSG=.dockerignore doit contenir la ligne .env" & goto :fail)

echo == Construction et demarrage ==
docker compose up -d --build || (set "MSG=Echec du build ou du demarrage." & goto :fail)

echo == Test du webhook ==
docker compose exec -T webhook python3.11 -c "import time,urllib.request as u; time.sleep(10); print(u.urlopen('http://localhost:8000/health',timeout=5).read().decode())" || (set "MSG=Le webhook ne repond pas : docker compose logs webhook" & goto :fail)

echo == Test Oracle, lire le resultat ci-dessous ==
docker compose exec -T webhook python3.11 -c "import logging; logging.basicConfig(level=logging.INFO); import db; db.check_connection()"

echo.
echo Webhook   : http://localhost:8000/health
echo Streamlit : http://localhost:8501
docker compose config --services | findstr /b /c:"ngrok" >nul && (echo ngrok     : http://localhost:4040) || (echo Pour recevoir les evenements Facebook, lancez aussi : ngrok http 8000)
pause
exit /b 0

:fail
echo ERREUR : %MSG%
pause
exit /b 1
