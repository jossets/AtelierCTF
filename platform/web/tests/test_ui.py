"""Cadre des pages (index, notifications), page d'un sujet en cellules, messages des enseignants."""
import re
from datetime import timedelta

from sqlalchemy import select

from app import notify, realtime
from app.instances import ensure_host
from app.models import Broadcast, EventMode, Instance, InstanceKind, InstanceState, Role, User, utcnow
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401
from tests.test_live import FAST, live, make_class, make_event, read_stream  # noqa: F401
from tests.test_student import challs  # noqa: F401

FAST_NOTIFY = dict(FAST, sse_coalesce_notify=0.05)


def form(client, path, **data):
    return client.post(path, data={**data, "csrf_token": csrf(client)})


def broadcast(client, text="Pause de 10 min", target="all", hours="4"):
    return form(client, "/teacher/broadcast", text=text, target=target, hours=hours)


def as_prof(client):
    login(client, email="prof@exemple.org")


# --------------------------------------------------------------------------- index et cadre

def test_sidebar_lists_profile_themes_sets_scores_about(live):
    login(live)
    page = live.get("/").text
    assert 'class="sidebar"' in page and 'href="/account"' in page and "Alice" in page
    assert "Liste des challenges" in page and "<summary>T</summary>" in page and 'href="/sets/jeu"' in page
    assert 'href="/scoreboard"' in page and 'href="/about"' in page and 'class="notices"' in page
    assert 'href="/teacher"' not in page                                    # pas de liens enseignant
    assert "/static/ui.js" in page and page.count("/static/live.js") == 1
    assert 'aria-current="page"' in live.get("/sets/jeu").text              # sujet courant mis en évidence
    as_prof(live)
    assert 'href="/teacher/dashboard"' in live.get("/").text


def test_login_page_has_no_sidebar(live):
    page = live.get("/login").text
    assert 'class="sidebar"' not in page and "notices" not in page


def test_sidebar_hides_scores_during_exam(live):
    make_event(live, EventMode.examen)
    login(live)
    page = live.get("/").text
    assert 'href="/scoreboard"' not in page and 'href="/about"' in page


def test_about_page(live):
    login(live)
    r = live.get("/about")
    assert r.status_code == 200 and "mon_premier_ctf" in r.text


# --------------------------------------------------------------------------- page d'un sujet

def test_set_page_shows_every_challenge_as_a_cell(live):
    login(live)
    page = live.get("/sets/jeu").text
    for cid in ("jeu-a", "jeu-b", "jeu-c"):
        assert f'id="c-{cid}"' in page and f'action="/c/{cid}/answer#c-{cid}"' in page
    assert "Regarde bien" in page and "Un" in page and "doc.txt" in page    # indice, choix du QCM, pièce jointe
    assert "<script>alert" not in page                                      # intro échappée


def test_answer_from_set_page_returns_to_the_cell(live):
    login(live)
    r = form(live, "/c/jeu-a/answer", flag="FAUX", back="set")
    assert r.status_code == 200 and 'id="c-jeu-a"' in r.text and 'id="c-jeu-b"' in r.text
    assert 'class="error"' in r.text
    r = form(live, "/c/jeu-a/answer", flag="FLAG_OK", back="set")
    assert "+5 pt" in r.text and 'class="cell solved" id="c-jeu-a"' in r.text
    assert "1/4 résolu" in r.text
    # Depuis la page du challenge seul, comportement inchangé
    r = form(live, "/c/jeu-b/answer", choice=["0", "2"])
    assert r.status_code == 200 and 'id="c-jeu-a"' not in r.text


def test_challenge_page_still_works_alone(live):
    login(live)
    page = live.get("/c/jeu-a").text
    assert 'action="/c/jeu-a/answer"' in page and 'href="/sets/jeu#c-jeu-a"' in page


# --------------------------------------------------------------------------- notifications : instances

def test_notify_fragment_lists_active_instances(live):
    with db(live) as s:
        host_id = ensure_host(s, live.app.state.settings).id
        s.add(Instance(id="i-1", user_id=live.ids["alice"], host_id=host_id, kind=InstanceKind.box, box="web",
                       challenge_id="jeu-a", state=InstanceState.running, expires_at=utcnow() + timedelta(minutes=5)))
        s.add(Instance(id="i-2", user_id=live.ids["bob"], host_id=host_id, kind=InstanceKind.box, box="autre",
                       state=InstanceState.running, expires_at=utcnow() + timedelta(minutes=5)))
        s.commit()
    login(live)
    r = live.get("/notify/fragment?back=/sets/jeu")
    assert r.status_code == 200 and "data-expires=" in r.text and "web" in r.text and "autre" not in r.text
    assert 'name="next" value="/sets/jeu"' in r.text and "/instances/i-1/extend" in r.text
    assert 'value="/"' in live.get("/notify/fragment?back=https://evil.example").text   # pas de redirection ouverte
    assert "data-expires=" in live.get("/").text                           # aussi dans la page complète


# --------------------------------------------------------------------------- messages des enseignants

def test_broadcast_is_teacher_only_and_validated(live):
    login(live)
    assert broadcast(live).status_code == 403
    as_prof(live)
    assert broadcast(live, text="   ").status_code == 422
    assert broadcast(live, text="x" * 501).status_code == 422
    assert broadcast(live, hours="5").status_code == 422
    assert broadcast(live, target="class:999").status_code == 404
    assert broadcast(live, target="nimporte").status_code == 400
    assert live.post("/teacher/broadcast", data={"text": "x"}).status_code == 403  # CSRF
    r = broadcast(live, text="Pause\nreprise à 15 h")
    assert r.headers["location"] == "/teacher?ok=msg"
    assert "Message diffusé" in live.get("/teacher?ok=msg").text


def test_broadcast_targets(live):
    as_prof(live)
    cid = make_class(live, "alice")
    eid = make_event(live, emails=("bob@exemple.org",))
    broadcast(live, text="Pour tous")
    broadcast(live, text="Pour G1", target=f"class:{cid}")
    broadcast(live, text="Pour le TP", target=f"event:{eid}")
    login(live)                                                             # alice : classe G1
    page = live.get("/notify/fragment").text
    assert "Pour tous" in page and "Pour G1" in page and "Pour le TP" not in page
    login(live, email="bob@exemple.org")                                    # bob : inscrit à l'event
    page = live.get("/").text
    assert "Pour tous" in page and "Pour G1" not in page and "Pour le TP" in page
    as_prof(live)
    assert "Pour G1" in live.get("/notify/fragment").text                   # l'enseignant voit tout


def test_broadcast_escaped_expires_and_can_be_ended(live):
    as_prof(live)
    broadcast(live, text="<script>alert(1)</script>")
    with db(live) as s:
        b = s.scalar(select(Broadcast))
        bid = b.id
    login(live)
    page = live.get("/notify/fragment").text
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
    as_prof(live)
    assert form(live, f"/teacher/broadcast/{bid}/end").headers["location"] == "/teacher?ok=msg-end"
    assert form(live, "/teacher/broadcast/999/end").status_code == 404
    login(live)
    assert "alert(1)" not in live.get("/notify/fragment").text
    with db(live) as s:                                                     # expiration naturelle
        b = s.get(Broadcast, bid)
        b.expires_at = utcnow() - timedelta(seconds=1)
        s.commit()
        assert notify.visible_broadcasts(s, s.get(User, live.ids["alice"])) == []


def test_notify_stream_relays_messages_and_own_instances_only(make_client, challs):  # noqa: F811
    client = make_client(challs_dir=challs, **FAST_NOTIFY)
    alice = add_user(client)
    add_user(client, email="prof@exemple.org", role=Role.teacher, name="Prof")
    login(client)

    def fire():
        hub = client.app.state.hub
        hub.dispatch(realtime.message("inst", user_id=alice + 100))         # instance de quelqu'un d'autre : ignoré
        hub.dispatch(realtime.message("sub", user_id=alice))               # soumission : ignoré
        hub.dispatch(realtime.message("msg", user_id=999))                 # message : relayé

    status, body = read_stream(client, "/notify/stream", fire)
    assert status == 200 and body.count("event: update") == 1

    def own():
        client.app.state.hub.dispatch(realtime.message("inst", user_id=alice))

    assert read_stream(client, "/notify/stream", own)[1].count("event: update") == 1


def test_broadcast_publishes_a_signal(live):
    seen = []
    live.app.state.hub.dispatch = lambda m, _orig=live.app.state.hub.dispatch: (seen.append(m), _orig(m))
    as_prof(live)
    broadcast(live)
    assert [m["k"] for m in seen] == ["msg"]


# --------------------------------------------------------------------------- fichiers statiques, cellules repliables

def test_static_urls_are_versioned_and_cached(live):
    login(live)
    page = live.get("/").text
    css = re.search(r'href="(/static/style\.css\?v=[0-9a-f]{10})"', page)
    assert css and re.search(r'src="/static/ui\.js\?v=[0-9a-f]{10}"', page)
    r = live.get(css.group(1))
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert live.get("/static/style.css").headers["cache-control"] == "no-cache"    # sans version : revalidé
    assert live.get("/static/nope.css?v=1").status_code == 404


def test_edit_icon_on_set_page_only_for_teachers(live):
    login(live)
    page = live.get("/sets/jeu").text
    assert "/teacher/challs/edit" not in page
    as_prof(live)
    page = live.get("/sets/jeu").text
    assert 'href="/teacher/challs/edit?path=jeu/a/challenge.yml"' in page
    assert page.count("/teacher/challs/edit?path=") == 4                     # un par challenge du sujet


def test_set_cells_can_be_folded_and_start_open(live):
    login(live)
    page = live.get("/sets/jeu").text
    assert page.count("data-cell-toggle") == 4 and 'aria-expanded="true"' in page
    assert "folded" not in page                                            # tout est déplié par défaut
    assert 'aria-controls="b-1"' in page and 'id="b-1"' in page and "data-fold-all" in page
    assert '<ol class="toc">' in page and '<span class="num">01</span>' in page
