FROM python:3.13.1-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv/agent
COPY pyproject.toml ./
COPY atelier_agent ./atelier_agent
RUN pip install .

# L'agent tourne en root : il parle au socket Docker, ce qui équivaut de toute façon à root sur l'hôte.
# La même image sert de relais TCP (python -m atelier_agent.relay), lancé par l'agent en utilisateur nobody,
# en lecture seule et sans aucune capacité.
VOLUME /var/lib/atelier-agent
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import os,urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8100/health', headers={'Authorization': 'Bearer ' + os.environ['ATELIER_AGENT_TOKEN']}), timeout=4)"

CMD ["uvicorn", "atelier_agent.api:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8100"]
