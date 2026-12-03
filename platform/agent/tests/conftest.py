import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from atelier_agent.config import AgentSettings  # noqa: E402

TOKEN = "t" * 40
SCOPE = "ateliertest"
TEST_IMAGE = "traefik/whoami:v1.11"     # petite image HTTP sur le port 80
RELAY_IMAGE = "atelier/agent:dev"        # docker build -t atelier/agent:dev platform/agent


def make_settings(**kw) -> AgentSettings:
    base = dict(token=TOKEN, scope=SCOPE, image_patterns=["traefik/whoami:*", "atelier/*"],
                relay_image=RELAY_IMAGE, publish_ip="127.0.0.1", public_host="127.0.0.1",
                port_min=28000, port_max=28999, state_file=None, cleanup_interval=0, route_mode="path")
    base.update(kw)
    return AgentSettings(**base)


def _docker():
    try:
        import docker
        client = docker.from_env(timeout=60)
        client.ping()
        return client
    except Exception:  # noqa: BLE001
        return None


def _purge(client) -> None:
    for c in client.containers.list(all=True, filters={"label": f"atelier.scope={SCOPE}"}):
        c.remove(force=True)
    for n in client.networks.list(filters={"label": f"atelier.scope={SCOPE}"}):
        n.remove()


@pytest.fixture(scope="session")
def docker_client():
    client = _docker()
    if client is None:
        pytest.skip("démon Docker indisponible")
    for image in (TEST_IMAGE, RELAY_IMAGE):
        try:
            client.images.get(image)
        except Exception:  # noqa: BLE001
            pytest.skip(f"image {image} absente")
    yield client
    _purge(client)


@pytest.fixture
def orch(docker_client):
    from atelier_agent.orchestrator import Orchestrator
    from atelier_agent.state import ExpiryStore
    _purge(docker_client)
    o = Orchestrator(make_settings(), client=docker_client, store=ExpiryStore(None))
    yield o
    _purge(docker_client)


def box_request(user=1, policy="isolated", tcp=None, http=True, image=TEST_IMAGE, box="demo", ttl=600, **kw):
    svc = {"image": image}
    if http:
        svc["http"] = {"port": 80}
    if tcp:
        svc["tcp"] = tcp
    return {"instance_id": str(uuid.uuid4()), "user": user, "box": box, "network_policy": policy, "ttl": ttl,
            "services": {"main": svc}, **kw}
