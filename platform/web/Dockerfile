FROM python:3.13.1-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv/atelier

COPY pyproject.toml alembic.ini ./
COPY app ./app
COPY migrations ./migrations
RUN pip install .

# Les challenges sont montés sur /srv/challs, les originaux des fichiers modifiés depuis l'éditeur web sur /srv/edits
# (voir docker-compose.web.yml). Les deux doivent être inscriptibles par l'utilisateur ci-dessous.
ENV ATELIER_CHALLS_DIR=/srv/challs \
    ATELIER_EDITS_DIR=/srv/edits

RUN useradd --system --uid 10001 --no-create-home atelier
USER atelier

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"

# Migrations, indexation des challenges (une erreur dans un YAML n'empêche pas de démarrer), puis serveur.
# Une seule instance du service : deux migrations simultanées se marcheraient dessus.
# --timeout-graceful-shutdown : les flux SSE (temps réel) ne se terminent pas d'eux-mêmes ; on ne les attend pas.
CMD ["sh", "-c", "alembic upgrade head && { python -m app.cli sync-challenges || true; } && exec uvicorn app.main:app_factory --factory --host 0.0.0.0 --port 8000 --proxy-headers --timeout-graceful-shutdown 5"]
