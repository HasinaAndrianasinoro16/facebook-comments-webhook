# Oracle Linux avec Instant Client 19 déjà installé (mode Thick)
FROM ghcr.io/oracle/oraclelinux9-instantclient:19

RUN dnf install -y python3.11 python3.11-pip && dnf clean all

WORKDIR /app
COPY requirements.txt .
RUN python3.11 -m pip install --no-cache-dir -r requirements.txt streamlit pandas

COPY . .

EXPOSE 8000
CMD ["python3.11", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
