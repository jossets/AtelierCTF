"""Tests sans Docker : validation des demandes, configuration, labels Traefik, relais TCP, état."""
import asyncio
import uuid

import pytest
from pydantic import ValidationError

from atelier_agent import relay
from atelier_agent.orchestrator import AgentError, Orchestrator
from atelier_agent.schemas import InstanceCreate
from atelier_agent.state import ExpiryStore
from conftest import box_request, make_settings


def test_request_validation():
    InstanceCreate.model_validate(box_request(tcp=[{"port": 22, "publish": True}]))
    bad = [
        {"box": "Majuscules"}, {"box": "a_b"}, {"box": "-a"}, {"user": 0}, {"ttl": 10},
        {"services": {}}, {"services": {"Bad_Name": {"image": "ctf-x"}}},
        {"services": {"main": {"image": "ctf-x", "privileged": True}}},           # champ inconnu refusé
        {"services": {"main": {"image": "ctf-x", "volumes": ["/:/host"]}}},
        {"services": {"main": {"image": "ctf-x", "env": {"A-B": "1"}}}},
        {"services": {"main": {"image": "ctf-x", "resources": {"memory": "lots"}}}},
        {"services": {"main": {"image": "ctf x"}}},
        {"extra": 1},
    ]
    for override in bad:
        with pytest.raises(ValidationError):
            InstanceCreate.model_validate({**box_request(), **override})


def test_settings_validation():
    with pytest.raises(ValidationError):
        make_settings(token="court")
    with pytest.raises(ValidationError):
        make_settings(scope="Avec-Tiret")
    with pytest.raises(ValidationError):
        make_settings(port_min=30000, port_max=20000)
    assert make_settings(image_patterns="ctf-*, atelier/*").image_patterns == ["ctf-*", "atelier/*"]


class _FakeImages:
    def __init__(self, present):
        self.present = present

    def get(self, name):
        from docker.errors import ImageNotFound
        if name not in self.present:
            raise ImageNotFound(name)


class _FakeClient:
    def __init__(self, present=()):
        self.images = _FakeImages(set(present))


def test_image_allowlist():
    o = Orchestrator(make_settings(image_patterns=["ctf-*"]), client=_FakeClient(["ctf-demo"]), store=ExpiryStore(None))
    o.check_image("ctf-demo")
    with pytest.raises(AgentError) as e:
        o.check_image("alpine:3.20")
    assert e.value.status == 403
    with pytest.raises(AgentError) as e:
        o.check_image("ctf-absente:1")
    assert e.value.status == 422


class _FakeContainer:
    def __init__(self, name, labels):
        self.name, self.labels = name, labels


class _FakeContainers:
    """Liste (api.containers) puis inspection (containers.get), comme le SDK ; ``vanished`` : supprimés entre les deux."""

    def __init__(self, items, vanished=()):
        self.items, self.vanished = items, set(vanished)

    def get(self, cid):
        from docker.errors import NotFound
        if cid in self.vanished:
            raise NotFound(cid)
        return next(c for c in self.items if c.name == cid)


class _FakeApi:
    def __init__(self, client):
        self.client = client

    def containers(self, all=False, filters=None):
        return [{"Id": c.name} for c in self.client.containers.items]


def _client_with(containers):
    client = _FakeClient()
    client.containers = containers
    client.api = _FakeApi(client)
    return client


def test_listing_tolerates_concurrent_removal():
    a = str(uuid.uuid4())
    client = _client_with(_FakeContainers([
        _FakeContainer("gone", {"atelier.instance": a, "atelier.service": "main", "atelier.http_port": "80"}),
        _FakeContainer("kept", {"atelier.instance": a, "atelier.service": "web", "atelier.http_port": "80"}),
    ], vanished={"gone"}))
    o = Orchestrator(make_settings(), client=client, store=ExpiryStore(None))
    assert [c.name for c in o._containers()] == ["kept"]
    assert list(o.traefik_config()["http"]["services"]) == [f"ateliertest-{a}-web"]


def test_traefik_config_path_and_fqdn():
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    client = _client_with(_FakeContainers([
        _FakeContainer("c1", {"atelier.instance": a, "atelier.service": "main", "atelier.http_port": "8080",
                              "atelier.route": "path"}),
        _FakeContainer("c2", {"atelier.instance": b, "atelier.service": "web", "atelier.http_port": "80",
                              "atelier.route": "fqdn"}),
        _FakeContainer("c3", {"atelier.instance": b, "atelier.service": "x", "atelier.http_port": "oups"}),
    ]))
    o = Orchestrator(make_settings(traefik_middlewares="atelier-auth@file", public_host="lab01.exemple.org",
                                   public_port=8443, url_scheme="https"), client=client, store=ExpiryStore(None))
    http = o.traefik_config()["http"]
    ra, rb = f"ateliertest-{a}-main", f"ateliertest-{b}-web"
    assert set(http["routers"]) == {ra, rb}
    assert http["routers"][ra]["rule"] == f"PathPrefix(`/i/{a}/main/`)"
    assert http["routers"][ra]["middlewares"] == ["atelier-auth@file", f"{ra}-strip"]  # contrôle d'accès en premier
    assert http["middlewares"][f"{ra}-strip"] == {"stripPrefix": {"prefixes": [f"/i/{a}/main"]}}
    assert http["services"][ra] == {"loadBalancer": {"servers": [{"url": "http://c1:8080"}]}}
    assert http["routers"][rb]["rule"] == f"Host(`{b}-web.lab01.exemple.org`)"
    assert http["routers"][rb]["middlewares"] == ["atelier-auth@file"]
    assert o._url(a, "main", "path") == f"https://lab01.exemple.org:8443/i/{a}/main/"
    client.containers = _FakeContainers([])
    assert o.traefik_config() == {}


def test_resources_are_capped():
    o = Orchestrator(make_settings(max_memory_mb=1024, max_cpus=2, max_pids=500), client=_FakeClient(),
                     store=ExpiryStore(None))
    req = InstanceCreate.model_validate(box_request())
    svc = req.services["main"].model_copy(update={"resources": {"memory": "8g", "cpus": 16, "pids": 99999}})
    svc = type(req.services["main"]).model_validate(svc.model_dump())
    res = o._resources(svc)
    assert res["mem_limit"] == "1024m" and res["nano_cpus"] == 2_000_000_000 and res["pids_limit"] == 500


def _svc(**extra):
    req = box_request()
    req["services"]["main"].update(extra)
    return InstanceCreate.model_validate(req).services["main"]


def test_hardening_validation():
    ok = _svc(read_only=True, no_new_privileges=True,
              tmpfs=[{"path": "/tmp", "size": "16m", "mode": "1777"}, {"path": "/var/lib/mysql", "uid": 2005,
                                                                         "gid": 2005, "mode": "0700"}])
    assert ok.read_only and ok.no_new_privileges and len(ok.tmpfs) == 2
    bad_tmpfs = [
        {"path": "/"}, {"path": "tmp"}, {"path": "/proc"}, {"path": "/sys/fs"}, {"path": "/dev/shm"},
        {"path": "/a/../etc"}, {"path": "/a/./b"}, {"path": "/a b"}, {"path": "/a,size=9g"}, {"path": "/a:b"},
        {"path": "/t", "mode": "4755"}, {"path": "/t", "mode": "2775"}, {"path": "/t", "mode": 448},
        {"path": "/t", "mode": "0700,uid=0"}, {"path": "/t", "size": "beaucoup"}, {"path": "/t", "uid": -1},
        {"path": "/t", "uid": 70000}, {"path": "/t", "options": "exec"},
    ]
    for t in bad_tmpfs:
        with pytest.raises(ValidationError):
            _svc(tmpfs=[t])
    with pytest.raises(ValidationError):
        _svc(tmpfs=[{"path": "/tmp"}, {"path": "/tmp"}])
    with pytest.raises(ValidationError):
        _svc(tmpfs=[{"path": f"/t{i}"} for i in range(17)])


def test_hardening_options():
    o = Orchestrator(make_settings(), client=_FakeClient(), store=ExpiryStore(None))
    assert o._hardening(_svc(), "512m") == {}   # rien par défaut : challenges setuid / inscriptibles intacts
    h = o._hardening(_svc(read_only=True, no_new_privileges=True, tmpfs=[
        {"path": "/tmp", "size": "16m", "mode": "1777"},
        {"path": "/var/lib/mysql", "size": "8g", "uid": 2005, "gid": 2005, "mode": "0700", "exec": True}]), "512m")
    assert h["read_only"] is True and h["security_opt"] == ["no-new-privileges"]
    assert h["tmpfs"] == {"/tmp": "rw,nosuid,nodev,noexec,size=16m,mode=1777",
                          "/var/lib/mysql": "rw,nosuid,nodev,exec,size=512m,mode=0700,uid=2005,gid=2005"}


def test_expiry_store_persists(tmp_path):
    f = tmp_path / "s" / "state.json"
    s = ExpiryStore(f)
    s.set("a", 10.0)
    s.set("b", 20.0)
    s.keep_only({"b"})
    assert ExpiryStore(f).get("b") == 20.0 and ExpiryStore(f).get("a") is None
    f.write_text("pas du json")
    assert ExpiryStore(f).get("b") is None  # fichier corrompu : on repart des labels


def test_relay_forwards_bytes():
    async def scenario():
        async def echo(r, w):
            data = await r.read(100)
            w.write(b"echo:" + data)
            await w.drain()
            w.close()

        upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
        up_port = upstream.sockets[0].getsockname()[1]
        probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        listen = probe.sockets[0].getsockname()[1]
        probe.close()
        await probe.wait_closed()
        task = asyncio.create_task(relay.serve("127.0.0.1", up_port, listen))
        await asyncio.sleep(0.2)
        r, w = await asyncio.open_connection("127.0.0.1", listen)
        w.write(b"bonjour")
        await w.drain()
        answer = await asyncio.wait_for(r.read(100), 5)
        task.cancel()
        upstream.close()
        return answer

    assert asyncio.run(scenario()) == b"echo:bonjour"
