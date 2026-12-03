"""Tests d'intégration contre un vrai démon Docker (Docker Desktop en dev). Ignorés sans Docker."""
import time
import urllib.request
import uuid

import pytest
from fastapi.testclient import TestClient

from atelier_agent.api import create_app
from atelier_agent.orchestrator import AgentError
from atelier_agent.schemas import InstanceCreate
from conftest import RELAY_IMAGE, SCOPE, TOKEN, box_request, make_settings

pytestmark = pytest.mark.docker


def create(orch, **kw):
    return orch.create(InstanceCreate.model_validate(box_request(**kw)))


def http_get(hostport: str, timeout=10.0) -> str:
    deadline = time.time() + timeout
    while True:
        try:
            with urllib.request.urlopen(f"http://{hostport}/", timeout=3) as r:
                return r.read().decode()
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(0.3)


def test_isolated_box_is_confined(orch, docker_client):
    info = create(orch, user=101)
    assert info.state == "running" and info.user == 101 and info.box == "demo"
    main = info.services["main"]
    assert main.host == "demo"
    assert main.url == f"http://127.0.0.1/i/{info.id}/main/"

    c = docker_client.containers.get(main.container)
    hc = c.attrs["HostConfig"]
    assert hc["Privileged"] is False and not hc.get("Binds") and not hc.get("Devices")
    assert hc["Memory"] == 512 * 1024 * 1024 and hc["PidsLimit"] == 256 and hc["NanoCpus"] == 1_000_000_000
    assert hc["NetworkMode"] == f"{SCOPE}-u101"
    assert c.labels["atelier.user"] == "101" and c.labels["atelier.instance"] == info.id
    assert c.labels["atelier.http_port"] == "80" and c.labels["atelier.route"] == "path"
    routers = orch.traefik_config()["http"]["routers"]
    assert list(routers) == [f"{SCOPE}-{info.id}-main"]
    aliases = c.attrs["NetworkSettings"]["Networks"][f"{SCOPE}-u101"]["Aliases"]
    assert "demo" in aliases and "demo-main" in aliases

    net = docker_client.networks.get(f"{SCOPE}-u101")
    assert net.attrs["Internal"] is True  # pas de sortie, pas d'accès à l'hôte


def test_fqdn_mode_overrides_path_routes(orch):
    orch.s = orch.s.model_copy(update={"route_mode": "fqdn", "public_host": "localhost", "public_port": 8080})
    req = box_request(user=102)
    req["services"]["main"]["http"]["route"] = "path"   # ce qu'écrit cfg2yml : ignoré en mode fqdn
    info = orch.create(InstanceCreate.model_validate(req))
    assert info.services["main"].url == f"http://{info.id}-main.localhost:8080/"
    router = orch.traefik_config()["http"]["routers"][f"{SCOPE}-{info.id}-main"]
    assert router["rule"] == f"Host(`{info.id}-main.localhost`)" and router["middlewares"] == []


def test_students_get_separate_networks(orch, docker_client):
    a = create(orch, user=201)
    b = create(orch, user=202, policy="internet")
    net_a = docker_client.networks.get(f"{SCOPE}-u201")
    net_b = docker_client.networks.get(f"{SCOPE}-u202")
    assert net_a.id != net_b.id and net_b.attrs["Internal"] is False
    ca = docker_client.containers.get(a.services["main"].container)
    assert list(ca.attrs["NetworkSettings"]["Networks"]) == [f"{SCOPE}-u201"]
    assert len(orch.list(user=201)) == 1 and len(orch.list()) == 2
    assert b.network_policy == "internet"


def test_isolated_published_port_goes_through_relay(orch, docker_client):
    info = create(orch, user=301, http=False, tcp=[{"port": 80, "publish": True}])
    hostport = info.services["main"].tcp["80"]
    port = int(hostport.split(":")[1])
    assert 28000 <= port <= 28999
    assert "Hostname: demo" in http_get(hostport)  # le relais joint bien le challenge
    relays = docker_client.containers.list(filters={"label": [f"atelier.instance={info.id}", "atelier.role=relay"]})
    assert len(relays) == 1
    hc = relays[0].attrs["HostConfig"]
    assert hc["CapDrop"] == ["ALL"] and hc["ReadonlyRootfs"] is True and relays[0].attrs["Config"]["User"] == "65534:65534"
    main = docker_client.containers.get(info.services["main"].container)
    assert not any(main.attrs["NetworkSettings"]["Ports"].values())  # le challenge lui-même ne publie rien


def test_internet_published_port_is_direct(orch, docker_client):
    info = create(orch, user=302, policy="internet", http=False, tcp=[{"port": 80, "publish": True}])
    assert "Hostname: demo" in http_get(info.services["main"].tcp["80"])
    assert not docker_client.containers.list(filters={"label": [f"atelier.instance={info.id}", "atelier.role=relay"]})


def test_create_is_idempotent_and_flag_injected(orch, docker_client):
    req = InstanceCreate.model_validate(box_request(user=401, flag="FLAG_perso_123"))
    first = orch.create(req)
    again = orch.create(req)
    assert first.id == again.id
    assert len(docker_client.containers.list(all=True, filters={"label": f"atelier.instance={first.id}"})) == 1
    env = docker_client.containers.get(first.services["main"].container).attrs["Config"]["Env"]
    assert "FLAG=FLAG_perso_123" in env


def test_requested_hardening_is_applied(orch, docker_client):
    req = box_request(user=402)
    req["services"]["main"].update(read_only=True, no_new_privileges=True,
                                   tmpfs=[{"path": "/tmp", "size": "8m", "mode": "1777"},
                                          {"path": "/srv/data", "uid": 1000, "gid": 1000, "mode": "0700"}])
    info = orch.create(InstanceCreate.model_validate(req))
    c = docker_client.containers.get(info.services["main"].container)
    hc = c.attrs["HostConfig"]
    assert hc["ReadonlyRootfs"] is True and hc["SecurityOpt"] == ["no-new-privileges"]
    assert hc["Tmpfs"] == {"/tmp": "rw,nosuid,nodev,noexec,size=8m,mode=1777",
                           "/srv/data": "rw,nosuid,nodev,noexec,size=64m,mode=0700,uid=1000,gid=1000"}
    assert "Hostname: demo" in http_get_in(docker_client, info)  # le service tourne en lecture seule
    # sans demande, rien ne change (challenges setuid)
    plain = docker_client.containers.get(create(orch, user=403).services["main"].container).attrs["HostConfig"]
    assert plain["ReadonlyRootfs"] is False and not plain.get("SecurityOpt") and not plain.get("Tmpfs")


def http_get_in(docker_client, info) -> str:
    """Le service répond-il ? Vérifié depuis son réseau (isolé : pas de port publié)."""
    c = docker_client.containers.run(RELAY_IMAGE, ["python", "-c",
                                     "import urllib.request,sys;print(urllib.request.urlopen(sys.argv[1],timeout=5)"
                                     ".read().decode())", f"http://{info.services['main'].host}/"],
                                     network=f"{SCOPE}-u{info.user}", detach=True, entrypoint=[],
                                     labels={"atelier.scope": SCOPE})
    try:
        c.wait(timeout=30)
        return c.logs().decode()
    finally:
        c.remove(force=True)


def test_policy_conflict(orch):
    create(orch, user=501, policy="isolated")
    with pytest.raises(AgentError) as e:
        create(orch, user=501, policy="internet")
    assert e.value.status == 409


def test_policy_change_when_network_empty(orch, docker_client):
    info = create(orch, user=502, policy="isolated")
    orch.delete(info.id)
    create(orch, user=502, policy="internet")
    assert docker_client.networks.get(f"{SCOPE}-u502").attrs["Internal"] is False


def test_rejected_images_leave_nothing(orch, docker_client):
    with pytest.raises(AgentError) as e:
        create(orch, user=601, image="nginx:latest")
    assert e.value.status == 403
    with pytest.raises(AgentError) as e:
        create(orch, user=601, image="atelier/inexistante:1")
    assert e.value.status == 422
    assert not docker_client.containers.list(all=True, filters={"label": f"atelier.user=601"})
    assert not docker_client.networks.list(names=[f"{SCOPE}-u601"])


def test_failed_start_rolls_back(orch, docker_client):
    req = box_request(user=602)
    req["services"]["db"] = {"image": "atelier/agent:dev"}  # second service : son relais échouera
    req["services"]["db"]["tcp"] = [{"port": 1, "publish": True}]
    s = orch.s.model_copy(update={"relay_image": None})
    orch.s = s
    with pytest.raises(AgentError):
        orch.create(InstanceCreate.model_validate(req))
    assert not docker_client.containers.list(all=True, filters={"label": "atelier.user=602"})
    assert not docker_client.networks.list(names=[f"{SCOPE}-u602"])


def test_extend_delete_and_cleanup(orch, docker_client):
    a = create(orch, user=701)
    b = create(orch, user=702)
    before = a.expires_at
    extended = orch.extend(a.id, 3000)
    assert extended.expires_at > before
    with pytest.raises(AgentError):
        orch.extend(a.id, 10 ** 7)

    orch.delete(a.id)
    with pytest.raises(AgentError) as e:
        orch.get(a.id)
    assert e.value.status == 404
    assert not docker_client.networks.list(names=[f"{SCOPE}-u701"])

    orch.store.set(b.id, time.time() - 1)  # expirée
    result = orch.cleanup()
    assert result["expired"] == [b.id]
    assert not docker_client.containers.list(all=True, filters={"label": "atelier.user=702"})
    assert not docker_client.networks.list(names=[f"{SCOPE}-u702"])


def test_reconcile_with_database(orch):
    keep = create(orch, user=801)
    drop = create(orch, user=802)
    ghost = str(uuid.uuid4())
    res = orch.reconcile({keep.id: time.time() + 99, ghost: time.time() + 99})
    assert res.removed == [drop.id] and res.missing == [ghost] and res.updated == 1
    assert [i.id for i in orch.list()] == [keep.id]


def test_host_capacity(orch):
    orch.s = orch.s.model_copy(update={"max_instances": 1})
    create(orch, user=901)
    with pytest.raises(AgentError) as e:
        create(orch, user=902)
    assert e.value.status == 503


def test_api_auth_and_roundtrip(orch):
    app = create_app(make_settings(), orchestrator=orch)
    with TestClient(app) as client:
        body = box_request(user=1001)
        assert client.post("/instances", json=body).status_code == 401
        assert client.get("/health", headers={"Authorization": "Bearer " + "x" * 40}).status_code == 401
        h = {"Authorization": f"Bearer {TOKEN}"}
        r = client.post("/instances", json=body, headers=h)
        assert r.status_code == 201, r.text
        iid = r.json()["id"]
        assert client.get("/instances?user=1001", headers=h).json()[0]["id"] == iid
        assert client.post(f"/instances/{iid}/extend", json={"ttl": 900}, headers=h).status_code == 200
        bad = {**box_request(user=1001), "services": {"main": {"image": "nginx:latest"}}}
        assert client.post("/instances", json=bad, headers=h).status_code == 403
        assert client.get("/health", headers=h).json()["instances"] == 1
        assert any("traefik/whoami:v1.11" in i["tags"] for i in client.get("/images", headers=h).json())
        assert client.delete(f"/instances/{iid}", headers=h).status_code == 204
        assert client.delete(f"/instances/{iid}", headers=h).status_code == 404
