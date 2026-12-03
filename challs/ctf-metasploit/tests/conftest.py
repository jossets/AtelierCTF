"""Fixtures communes : démarre la cible réelle `ctf-metasploit-lab:0.2.0` sous les mêmes contraintes que la
plateforme (`read_only`, tmpfs, `no-new-privileges`, voir `build/docker-compose.yml` et `set.yml`), puis la sonde
depuis le process pytest par les vrais protocoles (pas de simple ouverture de socket sans dialogue).

Ignoré dans son ensemble si Docker est indisponible ou si l'image n'est pas construite (voir le message de skip :
`docker build -t ctf-metasploit-lab:0.2.0 build/`), plutôt que d'échouer la suite.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass

import pytest

IMAGE = "ctf-metasploit-lab:0.2.0"
HOSTNAME = "ctf-metasploit"
SCOPE = "ctf-metasploit-tests"

# Mêmes tmpfs que build/docker-compose.yml et set.yml (docs/specs.md §7) : seuls points d'écriture de la cible
# `read_only`. `noexec,nosuid,nodev` comme les pose l'agent réel (platform/agent/atelier_agent/orchestrator.py).
TMPFS = {
    "/tmp": "size=16m,mode=1777,noexec,nosuid,nodev",
    "/run/mysqld": "uid=2005,gid=2005,noexec,nosuid,nodev",
    "/var/lib/mysql": "size=256m,uid=2005,gid=2005,mode=0700,noexec,nosuid,nodev",
    "/home/ftp": "uid=2000,gid=2000,mode=0700,noexec,nosuid,nodev",
    "/home/irc": "uid=2001,gid=2001,mode=0700,noexec,nosuid,nodev",
    "/srv/ftp": "uid=2000,gid=2000,mode=0755,noexec,nosuid,nodev",
    "/var/www/html/hidden": "uid=2004,gid=2004,mode=0755,noexec,nosuid,nodev",
}
PUBLISHED = ["21/tcp", "22/tcp", "80/tcp", "3306/tcp", "6200/tcp", "6667/tcp"]

# Flags de test (format accepté par `_FLAG_RE` du superviseur), distincts pour détecter toute confusion entre
# services : jamais utilisés en dehors de cette suite.
FLAGS = {
    "ctf-metasploit-ftp-anonymous": "ESNA_test_ftp_anon_0000000000000001",
    "ctf-metasploit-vsftpd-234": "ESNA_test_vsftpd_0000000000000002",
    "ctf-metasploit-http-hidden": "ESNA_test_http_hidden_0000000000003",
    "ctf-metasploit-unrealircd": "ESNA_test_unrealircd_0000000000004",
    "ctf-metasploit-mysql": "ESNA_test_mysql_0000000000000005",
}
NOT_CONFIGURED = "flag_non_configure_pour_ce_challenge"   # valeur de repli du superviseur (voir build/supervisor.py)


@dataclass
class Target:
    container: object
    ports: dict[str, int]   # "21/tcp" -> port hôte (127.0.0.1)
    network: object
    prober: object   # conteneur compagnon, même réseau : seul moyen fiable de tester le FTP passif (helpers.py,
                      # `_ftp_data_via_prober`) — le mode passif annonce l'IP de la cible *sur ce réseau*,
                      # injoignable depuis l'hôte Windows via le port publié (NAT), mais directe pour un
                      # conteneur du même réseau.

    def port(self, container_port: int) -> int:
        return self.ports[f"{container_port}/tcp"]

    def exec_root(self, cmd: list[str] | str, **kw):
        """Exécute une commande en root dans le conteneur (utilisateur par défaut : seul le superviseur l'est,
        les services tournent sous leur UID dédié) — pour inspecter l'état après une porte dérobée, jamais pour
        contourner les protocoles eux-mêmes."""
        if isinstance(cmd, str):
            cmd = ["sh", "-c", cmd]
        return self.container.exec_run(cmd, **kw)


def _docker():
    try:
        import docker
        client = docker.from_env(timeout=60)
        client.ping()
        return client
    except Exception:  # noqa: BLE001
        return None


def _purge(client) -> None:
    for c in client.containers.list(all=True, filters={"label": f"atelier-test.scope={SCOPE}"}):
        c.remove(force=True)
    for n in client.networks.list(filters={"label": f"atelier-test.scope={SCOPE}"}):
        n.remove()


@pytest.fixture(scope="session")
def docker_client():
    client = _docker()
    if client is None:
        pytest.skip("démon Docker indisponible")
    try:
        client.images.get(IMAGE)
    except Exception:  # noqa: BLE001
        pytest.skip(f"image {IMAGE} absente : docker build -t {IMAGE} build/")
    _purge(client)
    yield client
    _purge(client)


def _start(docker_client, env: dict[str, str]) -> Target:
    net = docker_client.networks.create(f"{SCOPE}-{uuid.uuid4().hex[:8]}", labels={"atelier-test.scope": SCOPE})
    container = docker_client.containers.run(
        IMAGE, detach=True, name=f"{SCOPE}-{uuid.uuid4().hex[:8]}", hostname=HOSTNAME, network=net.name,
        labels={"atelier-test.scope": SCOPE}, environment=env, read_only=True,
        security_opt=["no-new-privileges"], tmpfs=TMPFS,
        ports={p: ("127.0.0.1", None) for p in PUBLISHED},
        mem_limit="512m", pids_limit=300, privileged=False,
        # Pas de cap_drop : le superviseur a besoin des capacités par défaut de root (CAP_CHOWN, CAP_DAC_OVERRIDE,
        # CAP_NET_BIND_SERVICE pour les ports < 1024…), comme pour tout service réel (docs/specs.md §6.1 — seul le
        # relais TCP de l'agent, pas les challenges, tourne avec les capacités retirées).
    )
    deadline = time.monotonic() + 60
    while True:
        container.reload()
        if container.status != "running":
            logs = container.logs().decode(errors="replace")
            container.remove(force=True)
            net.remove()
            pytest.fail(f"la cible ne démarre pas (état {container.status}) :\n{logs}")
        if b"[irc] " in container.logs():   # dernier service démarré (voir SERVICES dans supervisor.py) : prêt
            break
        if time.monotonic() > deadline:
            logs = container.logs().decode(errors="replace")
            container.remove(force=True)
            net.remove()
            pytest.fail(f"la cible n'a pas fini de démarrer en 60 s :\n{logs}")
        time.sleep(0.3)
    ports = {p: int(container.attrs["NetworkSettings"]["Ports"][p][0]["HostPort"]) for p in PUBLISHED}
    prober = docker_client.containers.run(
        IMAGE, detach=True, name=f"{SCOPE}-prober-{uuid.uuid4().hex[:8]}", network=net.name,
        labels={"atelier-test.scope": SCOPE}, entrypoint=["sleep", "infinity"],
    )
    return Target(container=container, ports=ports, network=net, prober=prober)


def _stop(target: Target) -> None:
    target.container.remove(force=True)
    target.prober.remove(force=True)
    try:
        target.network.remove()
    except Exception:  # noqa: BLE001 - réseau déjà nettoyé par un run précédent interrompu
        pass


@pytest.fixture(scope="session")
def target(docker_client) -> Target:
    """Une cible, tous les flags dynamiques connus : réutilisée par la plupart des tests (démarrage ~8 s,
    MariaDB compris). Les tests qui ont besoin d'un environnement différent (repli mono-flag) en démarrent une
    autre eux-mêmes (voir `test_fallback.py`)."""
    t = _start(docker_client, {"ATELIER_FLAGS": json.dumps(FLAGS)})
    yield t
    _stop(t)


@pytest.fixture
def fresh_target(docker_client):
    """Fabrique pour une cible jetable avec un environnement choisi par le test (fonction, pas générateur)."""
    made: list[Target] = []

    def make(env: dict[str, str]) -> Target:
        t = _start(docker_client, env)
        made.append(t)
        return t

    yield make
    for t in made:
        _stop(t)
