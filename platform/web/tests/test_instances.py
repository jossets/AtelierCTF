import json
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from app import instances as svc
from app.agent_client import AgentError
from app.challenges import sync_challenges
from app.models import Instance, InstanceState, Role, Submission, utcnow
from app.security import dynamic_flag
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401

SECRET = "k" * 40  # celui de make_client
LAB = "http://lab.test:8080"


class FakeAgent:
    """Agent en mémoire : même contrat que platform/agent."""

    def __init__(self):
        self.instances: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.fail_with: AgentError | None = None

    def create(self, payload):
        self.calls.append(("create", payload))
        if self.fail_with:
            raise self.fail_with
        iid = payload["instance_id"]
        services = {}
        for name, s in payload["services"].items():
            services[name] = {
                "container": f"c-{iid}-{name}", "state": "running",
                "host": payload["box"] if name == "main" else f"{payload['box']}-{name}",
                "url": f"{LAB}/i/{iid}/{name}/" if s.get("http") else None,
                "tcp": {str(t["port"]): "lab.test:20001" for t in s.get("tcp", []) if t["publish"]},
            }
        info = {"id": iid, "state": "running", "network_policy": payload["network_policy"],
                "expires_at": (utcnow() + timedelta(seconds=payload["ttl"])).isoformat(), "services": services}
        self.instances[iid] = info
        return info

    def get(self, iid):
        return self.instances.get(iid)

    def extend(self, iid, ttl):
        self.calls.append(("extend", iid, ttl))
        if iid not in self.instances:
            raise AgentError(404, "instance inconnue")
        self.instances[iid]["expires_at"] = (utcnow() + timedelta(seconds=ttl)).isoformat()
        return self.instances[iid]

    def delete(self, iid):
        self.calls.append(("delete", iid))
        self.instances.pop(iid, None)

    def reconcile(self, items):
        self.calls.append(("reconcile", items))
        expected = {i["id"] for i in items}
        removed = sorted(set(self.instances) - expected)
        for iid in removed:
            del self.instances[iid]
        return {"removed": removed, "missing": sorted(expected - set(self.instances)), "updated": 0}


@pytest.fixture
def challs(tmp_path):
    root = tmp_path / "challs"
    for i in range(1, 5):
        d = root / f"jeu{i}" / "c"
        d.mkdir(parents=True)
        (root / f"jeu{i}" / "set.yml").write_text(
            f"id: jeu{i}\nbox: box{i}\nboxes:\n  box{i}:\n    ttl: 1200\n    services:\n      main:\n"
            f"        image: ctf-box{i}\n        env: {{SECRET: '{{{{ flag }}}}'}}\n        http: {{port: 80}}\n"
            f"        tcp: [{{port: 22, publish: true}}]\n", encoding="utf-8")
        validation = "{type: flag, dynamic: true, prefix: DYN_}" if i == 1 else "{type: flag, flag: F}"
        (d / "challenge.yml").write_text(
            f"id: jeu{i}-c\ntitle: {{fr: C{i}}}\npoints: 3\nvalidation: {validation}\n", encoding="utf-8")
        (d / "README.fr.md").write_text("URL {{ box.main.url }} hôte {{ box.main.host }} ssh {{ box.main.tcp.22 }}",
                                        encoding="utf-8")
    d = root / "partage" / "c"
    d.mkdir(parents=True)
    (root / "partage" / "set.yml").write_text(
        "id: partage\nbox: splunk\nboxes:\n  splunk:\n    shared: true\n    services:\n      main: {image: ctf-splunk}\n",
        encoding="utf-8")
    (d / "challenge.yml").write_text("id: partage-c\ntitle: {fr: P}\nvalidation: {type: flag, flag: X}\n",
                                     encoding="utf-8")
    return root


@pytest.fixture
def env(make_client, challs):  # noqa: F811
    client = make_client(challs_dir=challs, public_url="http://plateforme.test")
    client.app.state.agent = FakeAgent()
    with db(client) as s:
        sync_challenges(s, challs)
    add_user(client)
    login(client)
    return client


def post(client, path, **data):
    return client.post(path, data={**data, "csrf_token": csrf(client)})


def instances(client):
    with db(client) as s:
        return list(s.scalars(select(Instance).order_by(Instance.created_at)))


def test_start_box_and_statement_variables(env):
    r = post(env, "/c/jeu1-c/instance")
    assert r.status_code == 303 and r.headers["location"] == "/c/jeu1-c"
    [inst] = instances(env)
    assert inst.state == InstanceState.running and inst.box == "box1"
    payload = env.app.state.agent.calls[0][1]
    assert payload["network_policy"] == "isolated" and payload["ttl"] == 1200
    with db(env) as s:
        uid = inst.user_id
    flag = dynamic_flag(SECRET, uid, "jeu1-c", "DYN_")
    assert payload["flag"] == flag and payload["services"]["main"]["env"] == {"SECRET": flag}
    page = env.get("/c/jeu1-c").text
    assert f'URL <a href="{LAB}/i/{inst.id}/main/">' in page and "hôte box1" in page and "ssh lab.test:20001" in page
    assert f"/instances/{inst.id}/open/main" in page
    # relancer la même box renvoie l'instance existante
    post(env, "/c/jeu1-c/instance")
    assert len(instances(env)) == 1 and len(env.app.state.agent.calls) == 1


def _multi_flag_set(root, set_id, box="labo", challenges=()):
    (root / set_id).mkdir()
    (root / set_id / "set.yml").write_text(
        f"id: {set_id}\nbox: {box}\nboxes:\n  {box}:\n    services:\n      main:\n        image: ctf-labo\n"
        "        env: {FLAG: '{{ flag }}', ATELIER_FLAGS: '{{ flags_json }}', AUTRE: fixe}\n", encoding="utf-8")
    for cid, validation, extra in challenges:
        d = root / set_id / cid
        d.mkdir()
        (d / "challenge.yml").write_text(f"id: {cid}\ntitle: {{fr: {cid}}}\nvalidation: {validation}\n{extra}",
                                         encoding="utf-8")


def test_box_receives_all_dynamic_flags_of_its_challenges(env, challs):
    dyn = "{type: flag, dynamic: true, prefix: P_}"
    _multi_flag_set(challs, "labo", challenges=[
        ("labo-a", dyn, ""), ("labo-b", dyn, ""), ("labo-statique", "{type: flag, flag: S}", ""),
        ("labo-autre-box", dyn, "box: ailleurs\n")])
    _multi_flag_set(challs, "voisin", box="labo", challenges=[("voisin-a", dyn, "")])  # même nom de box, autre jeu
    with db(env) as s:
        sync_challenges(s, challs)
    post(env, "/c/labo-statique/instance")     # lancée depuis un challenge sans flag dynamique
    [inst] = instances(env)
    payload = env.app.state.agent.calls[-1][1]
    expected = {c: dynamic_flag(SECRET, inst.user_id, c, "P_") for c in ("labo-a", "labo-b")}
    main_env = payload["services"]["main"]["env"]
    assert json.loads(main_env["ATELIER_FLAGS"]) == expected
    assert main_env["AUTRE"] == "fixe" and payload["flag"] is None
    # relancer depuis un autre challenge de la box renvoie la même instance, qui a déjà tous les flags
    post(env, "/c/labo-a/instance")
    assert len(instances(env)) == 1


def test_hardening_options_reach_the_agent(env, challs):
    (challs / "dur" / "c").mkdir(parents=True)
    (challs / "dur" / "set.yml").write_text(
        "id: dur\nbox: dur\nboxes:\n  dur:\n    services:\n      main:\n        image: ctf-dur\n"
        "        read_only: true\n        no_new_privileges: true\n"
        "        tmpfs:\n          - {path: /tmp, size: 16m, mode: '1777'}\n"
        "          - {path: /var/lib/mysql, uid: 2005, gid: 2005, mode: '0700', ignore: x}\n", encoding="utf-8")
    (challs / "dur" / "c" / "challenge.yml").write_text("id: dur-c\ntitle: {fr: D}\nvalidation: {type: flag, flag: F}\n",
                                                        encoding="utf-8")
    with db(env) as s:
        sync_challenges(s, challs)
    post(env, "/c/dur-c/instance")
    main = env.app.state.agent.calls[-1][1]["services"]["main"]
    assert main["read_only"] is True and main["no_new_privileges"] is True
    assert main["tmpfs"] == [{"path": "/tmp", "size": "16m", "mode": "1777"},
                             {"path": "/var/lib/mysql", "uid": 2005, "gid": 2005, "mode": "0700"}]
    # sans option : rien n'est ajouté (challenges setuid inchangés)
    post(env, "/c/jeu2-c/instance")
    assert not {"read_only", "no_new_privileges", "tmpfs"} & set(env.app.state.agent.calls[-1][1]["services"]["main"])


def test_tmpfs_mode_must_be_quoted(env, challs):
    (challs / "oct" / "c").mkdir(parents=True)
    (challs / "oct" / "set.yml").write_text(
        "id: oct\nbox: oct\nboxes:\n  oct:\n    services:\n      main:\n        image: ctf-oct\n"
        "        tmpfs: [{path: /tmp, mode: 0700}]\n", encoding="utf-8")
    (challs / "oct" / "c" / "challenge.yml").write_text("id: oct-c\ntitle: {fr: O}\nvalidation: {type: flag, flag: F}\n",
                                                        encoding="utf-8")
    with db(env) as s:
        sync_challenges(s, challs)
    post(env, "/c/oct-c/instance")
    assert not env.app.state.agent.calls and not instances(env)


def test_box_flags_too_long_fails_cleanly(env, challs):
    _multi_flag_set(challs, "labo", challenges=[
        (f"labo-{i:03d}", "{type: flag, dynamic: true, prefix: " + "P" * 60 + "_}", "") for i in range(60)])
    with db(env) as s:
        sync_challenges(s, challs)
    r = post(env, "/c/labo-000/instance")
    assert r.status_code in (303, 500)
    [inst] = instances(env)
    assert inst.state == InstanceState.failed and not env.app.state.agent.calls


def test_statement_placeholder_without_instance(env):
    assert "⟨lancez l&#39;instance⟩" in env.get("/c/jeu2-c").text or "⟨lancez l'instance⟩" in env.get("/c/jeu2-c").text


def test_quota_stops_oldest(env):
    for i in (1, 2, 3, 4):
        post(env, f"/c/jeu{i}-c/instance")
    rows = instances(env)
    assert [r.state for r in rows] == [InstanceState.stopped, InstanceState.running, InstanceState.running,
                                       InstanceState.running]
    assert ("delete", rows[0].id) in env.app.state.agent.calls
    # le terminal ne compte pas dans le quota
    post(env, "/xterm")
    assert sum(1 for r in instances(env) if r.state == InstanceState.running) == 4


def test_extend_and_stop(env):
    post(env, "/c/jeu2-c/instance")
    [inst] = instances(env)
    before = inst.expires_at
    assert post(env, f"/instances/{inst.id}/extend", next="/c/jeu2-c").headers["location"] == "/c/jeu2-c"
    assert instances(env)[0].expires_at >= before
    assert post(env, f"/instances/{inst.id}/stop").status_code == 303
    assert instances(env)[0].state == InstanceState.stopped
    assert post(env, f"/instances/{inst.id}/stop").status_code == 404


def test_cannot_touch_someone_else_instance(env):
    post(env, "/c/jeu2-c/instance")
    [inst] = instances(env)
    add_user(env, email="bob@exemple.org", name="Bob")
    env.cookies.clear()
    login(env, email="bob@exemple.org")
    assert post(env, f"/instances/{inst.id}/stop").status_code == 404
    assert post(env, f"/instances/{inst.id}/extend").status_code == 404
    assert env.get(f"/instances/{inst.id}/open/main", follow_redirects=False).status_code == 404
    assert instances(env)[0].state == InstanceState.running


def test_shared_box_and_agent_failure(env):
    assert post(env, "/c/partage-c/instance").status_code == 400
    env.app.state.agent.fail_with = AgentError(403, "image non autorisée sur cet hôte : ctf-box2")
    r = post(env, "/c/jeu2-c/instance")
    assert r.status_code == 409 and "image non autorisée" in r.text
    assert instances(env)[0].state == InstanceState.failed
    env.app.state.agent.fail_with = None
    assert post(env, "/c/jeu2-c/instance").status_code == 303  # l'échec ne bloque pas un nouvel essai


def test_instances_disabled(make_client, challs):  # noqa: F811
    client = make_client(challs_dir=challs)
    with db(client) as s:
        sync_challenges(s, challs)
    add_user(client)
    login(client)
    assert "pas activées" in client.get("/c/jeu2-c").text
    assert post(client, "/c/jeu2-c/instance").status_code == 503


# --------------------------------------------------------------------------- accès via Traefik

def _open(client, iid):
    r = client.get(f"/instances/{iid}/open/main", follow_redirects=False)
    assert r.status_code == 303
    loc = urlsplit(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}" == LAB and loc.path == "/_atelier_auth"
    return parse_qs(loc.query)["t"][0]


def _forward(client, iid, cookie=None, method="GET"):
    headers = {"X-Forwarded-Host": "lab.test:8080", "X-Forwarded-Uri": f"/i/{iid}/main/page?x=1",
               "X-Forwarded-Proto": "http", "X-Forwarded-Method": method}
    client.cookies.clear()
    if cookie:
        headers["Cookie"] = f"atelier_i_{iid.replace('-', '')}={cookie}"
    return client.request(method, "/_forward_auth", headers=headers, follow_redirects=False)


def test_ticket_cookie_and_forward_auth(env):
    post(env, "/c/jeu2-c/instance")
    [inst] = instances(env)
    ticket = _open(env, inst.id)

    lab = env.__class__(env.app, base_url=LAB, follow_redirects=False)  # navigateur côté lab : aucun cookie plateforme
    r = lab.get(f"/_atelier_auth?t={ticket}")
    assert r.status_code == 303 and r.headers["location"] == f"/i/{inst.id}/main/"
    set_cookie = r.headers["set-cookie"]
    assert f"Path=/i/{inst.id}/" in set_cookie and "HttpOnly" in set_cookie
    assert "atelier_session" not in set_cookie
    cookie = set_cookie.split(";")[0].split("=", 1)[1]
    assert lab.get(f"/_atelier_auth?t={ticket}").status_code == 403  # ticket à usage unique

    probe = env.__class__(env.app, base_url="http://web:8000")
    assert _forward(probe, inst.id, cookie).status_code == 204
    assert _forward(probe, inst.id, cookie, method="POST").status_code == 204   # pas de CSRF ici
    r = _forward(probe, inst.id)
    assert r.status_code == 302 and r.headers["location"] == f"http://plateforme.test/instances/{inst.id}/open/main"
    assert _forward(probe, inst.id, method="POST").status_code == 401
    assert _forward(probe, inst.id, "a.b").status_code == 302

    # le cookie d'une instance n'ouvre pas une autre instance
    post(env, "/c/jeu3-c/instance")
    other = instances(env)[1]
    assert _forward(probe, other.id, cookie).status_code == 302

    # instance arrêtée : refus (après expiration du petit cache)
    env.app.state.access_cache._ok.clear()
    post(env, f"/instances/{inst.id}/stop")
    assert _forward(probe, inst.id, cookie).status_code == 302


def test_teacher_can_open_student_instance(env):
    post(env, "/c/jeu2-c/instance")
    [inst] = instances(env)
    add_user(env, email="prof@exemple.org", role=Role.teacher, name="Prof")
    env.cookies.clear()
    login(env, email="prof@exemple.org")
    ticket = _open(env, inst.id)
    lab = env.__class__(env.app, base_url=LAB, follow_redirects=False)
    assert lab.get(f"/_atelier_auth?t={ticket}").status_code == 303


def test_forged_or_foreign_tokens_rejected(env):
    post(env, "/c/jeu2-c/instance")
    [inst] = instances(env)
    lab = env.__class__(env.app, base_url=LAB, follow_redirects=False)
    assert lab.get("/_atelier_auth?t=abc.def").status_code == 403
    from app.security import sign
    other_purpose = sign(SECRET, "instance-cookie", {"i": inst.id, "u": inst.user_id, "n": "x", "s": "main"}, 60)
    assert lab.get(f"/_atelier_auth?t={other_purpose}").status_code == 403   # clé dérivée par usage
    probe = env.__class__(env.app, base_url="http://web:8000")
    ticket = sign(SECRET, "instance-ticket", {"i": inst.id, "u": inst.user_id}, 60)
    assert _forward(probe, inst.id, ticket).status_code == 302
    assert _forward(probe, str(uuid.uuid4())).status_code == 302
    r = probe.get("/_forward_auth", headers={"X-Forwarded-Host": "plateforme.test", "X-Forwarded-Uri": "/admin"})
    assert r.status_code == 403


def test_fqdn_target_parsing():
    from app.instance_access import target_from_forwarded
    iid, other = str(uuid.uuid4()), str(uuid.uuid4())
    assert target_from_forwarded(f"{iid}-web.lab01.exemple.org", "/") == (iid, "web", "fqdn")
    assert target_from_forwarded("lab01.exemple.org", f"/i/{iid}/main/x") == (iid, "main", "path")
    assert target_from_forwarded("lab01.exemple.org", f"/i/{iid}/../x") is None
    assert target_from_forwarded("lab01.exemple.org", "/") is None
    # L'hôte prime : le chemin /i/<A>/… ne permet pas de viser l'hôte de l'instance B.
    assert target_from_forwarded(f"{other}-web.lab01.exemple.org", f"/i/{iid}/web/x") == (other, "web", "fqdn")


def test_cookie_of_one_fqdn_instance_does_not_open_another(env):
    post(env, "/c/jeu2-c/instance")
    post(env, "/c/jeu3-c/instance")
    a, b = instances(env)
    from app.instance_access import make_cookie_value
    from app.models import User
    with db(env) as s:
        user = s.get(User, a.user_id)
        cookie_a = make_cookie_value(SECRET, s.get(Instance, a.id), user, 600)
    probe = env.__class__(env.app, base_url="http://web:8000")
    headers = {"X-Forwarded-Proto": "http", "X-Forwarded-Method": "GET",
               "Cookie": f"atelier_i_{a.id.replace('-', '')}={cookie_a}"}
    ok = probe.get("/_forward_auth", headers={**headers, "X-Forwarded-Host": f"{a.id}-main.lab.test",
                                               "X-Forwarded-Uri": "/"}, follow_redirects=False)
    assert ok.status_code == 204
    attack = probe.get("/_forward_auth", headers={**headers, "X-Forwarded-Host": f"{b.id}-main.lab.test",
                                                   "X-Forwarded-Uri": f"/i/{a.id}/main/x"}, follow_redirects=False)
    assert attack.status_code == 302 and b.id in attack.headers["location"]


def test_path_mode_blocks_service_workers(env):
    post(env, "/c/jeu2-c/instance")
    [inst] = instances(env)
    ticket = _open(env, inst.id)
    lab = env.__class__(env.app, base_url=LAB, follow_redirects=False)
    cookie = lab.get(f"/_atelier_auth?t={ticket}").headers["set-cookie"].split(";")[0].split("=", 1)[1]
    probe = env.__class__(env.app, base_url="http://web:8000")
    headers = {"X-Forwarded-Host": "lab.test:8080", "X-Forwarded-Uri": f"/i/{inst.id}/main/sw.js",
               "X-Forwarded-Proto": "http", "X-Forwarded-Method": "GET",
               "Cookie": f"atelier_i_{inst.id.replace('-', '')}={cookie}"}
    assert probe.get("/_forward_auth", headers=headers).status_code == 204
    assert probe.get("/_forward_auth", headers={**headers, "Service-Worker": "script"}).status_code == 403


def test_https_cookie_prefixes():
    from app.instance_access import cookie_name
    iid = str(uuid.uuid4())
    assert cookie_name(iid, True, host_only=True).startswith("__Host-atelier_i_")
    assert cookie_name(iid, True).startswith("__Secure-atelier_i_")
    assert cookie_name(iid, False, host_only=True).startswith("atelier_i_")


# --------------------------------------------------------------------------- flags dynamiques, balayage

def test_dynamic_flag_and_sharing_alert(env):
    with db(env) as s:
        from app.models import User
        alice = s.scalar(select(User.id).where(User.email == "alice@exemple.org"))
    bob = add_user(env, email="bob@exemple.org", name="Bob")
    r = post(env, "/c/jeu1-c/answer", flag=dynamic_flag(SECRET, bob, "jeu1-c", "DYN_"))
    assert "Flag incorrect" in r.text
    with db(env) as s:
        sub = s.scalar(select(Submission))
        assert sub.correct is False and sub.answer["shared_from"] == bob
    r = post(env, "/c/jeu1-c/answer", flag=dynamic_flag(SECRET, alice, "jeu1-c", "DYN_"))
    assert "Bravo" in r.text


def test_sweep_expires_and_reconciles(env):
    post(env, "/c/jeu2-c/instance")
    post(env, "/c/jeu3-c/instance")
    a, b = instances(env)
    agent = env.app.state.agent
    agent.instances["fantome"] = {}
    with db(env) as s:
        s.get(Instance, a.id).expires_at = utcnow() - timedelta(seconds=1)
        s.commit()
        result = svc.sweep(s, agent)
    assert result["expired"] == 1
    assert set(result["removed"]) == {"fantome", a.id}
    states = {i.id: i.state for i in instances(env)}
    assert states == {a.id: InstanceState.stopped, b.id: InstanceState.running}
    del agent.instances[b.id]  # perdue côté hôte
    with db(env) as s:
        svc.sweep(s, agent)
    assert instances(env)[1].state == InstanceState.failed


def test_network_policy_setting(env):
    add_user(env, email="prof@exemple.org", role=Role.teacher, name="Prof")
    env.cookies.clear()
    login(env, email="prof@exemple.org")
    h = {"X-CSRF-Token": csrf(env)}
    assert env.post("/api/teacher/network-policy", json={"policy": "internet"}, headers=h).json() == {"policy": "internet"}
    assert env.post("/api/teacher/network-policy", json={"policy": "tout"}, headers=h).status_code == 422
    post(env, "/c/jeu2-c/instance")
    assert env.app.state.agent.calls[-1][1]["network_policy"] == "internet"
