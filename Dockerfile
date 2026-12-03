FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# dépendances d'abord (meilleur cache de build)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# utilisateur sans droits root
RUN useradd -m homy
USER homy

EXPOSE 8000

# 1 seul worker : l'état et la connexion MQTT sont en mémoire
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--timeout", "120", "--bind", "0.0.0.0:8000", "app:app"]