"""Temps réel : signaux, flux SSE, tableau de bord enseignant, classement en direct (docs/specs.md §8)."""
import asyncio
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app import events, realtime
from app.challenges import sync_challenges
from app.models import EventMode, Membership, Role, SchoolClass, User, UserSession, utcnow
from app.security import dynamic_flag
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401
from tests.test_student import answer, challs  # noqa: F401

FAST = dict(sse_max_seconds=1.5, sse_coalesce_teacher=0.05, sse_coalesce_student=0.05, sse_heartbeat_seconds=0.2,
            sse_recheck_seconds=30)


@pytest.fixture
def live(make_client, challs):  # noqa: F811
    client = make_client(challs_dir=challs, **FAST)
    with db(client) as s:
        sync_challenges(s, challs)
    ids = {"alice": add_user(client), "bob": add_user(client, email="bob@exemple.org", name="Bob"),
           "prof": add_user(client, email="prof@exemple.org", role=Role.teacher, name="Prof")}
    client.ids = ids
    return client


def make_event(client, mode=EventMode.atelier, emails=("alice@exemple.org", "bob@exemple.org")):
    with db(client) as s:
        return events.save_event(s, events.EventData(
            name="TP", mode=mode, starts_at=utcnow() - timedelta(hours=1), ends_at=utcnow() + timedelta(hours=1),
            class_ids=[], user_emails=list(emails), challenge_ids=["jeu-a", "jeu-b"])).id


def make_class(client, *names):
    with db(client) as s:
        cls = SchoolClass(name="G1")
        s.add(cls)
        s.flush()
        for n in names:
            s.add(Membership(user_id=client.ids[n], class_id=cls.id))
        s.commit()
        return cls.id


def read_stream(client, url, during=None, delay=0.3):
    """Lit un flux SSE jusqu'à sa fin (sse_max_seconds), en déclenchant ``during`` pendant l'écoute."""
    if during is not None:
        threading.Timer(delay, during).start()
    with client.stream("GET", url) as r:
        if r.status_code != 200:
            return r.status_code, ""
        return 200, "".join(r.iter_text())


# --------------------------------------------------------------------------- hub

def test_hub_filters_and_limits():
    async def scenario():
        hub = realtime.Hub(max_total=3, max_per_user=2)
        a = hub.subscribe(1, lambda m: m["e"] == 5)
        b = hub.subscribe(1, lambda m: True)
        assert hub.subscribe(1, lambda m: True) is None           # 2 flux au plus par compte
        c = hub.subscribe(2, lambda m: 1 / 0)                     # filtre défaillant : ignoré
        assert hub.subscribe(3, lambda m: True) is None           # 3 au total
        hub.dispatch(realtime.message("sub", user_id=9, event_id=4))
        await asyncio.sleep(0)
        assert not a.event.is_set() and b.event.is_set() and not c.event.is_set()
        hub.unsubscribe(b)
        assert len(hub) == 2 and hub.subscribe(1, lambda m: True) is not None
        hub.close_all()
        await asyncio.sleep(0)
        assert a.event.is_set() and a.closed

    asyncio.run(scenario())


def test_listener_rejects_malformed_payloads():
    assert realtime._valid(realtime.message("sub", user_id=1, event_id=2, exam=True))
    for bad in ({}, {"k": "sub", "u": "1", "e": None, "x": False}, {"k": "evil", "u": 1, "e": None, "x": False}, []):
        assert not realtime._valid(bad)


# --------------------------------------------------------------------------- publication

def test_answers_publish_minimal_signals(live):
    eid = make_event(live, EventMode.examen)
    sent = []
    live.app.state.hub.dispatch = sent.append
    login(live)
    answer(live, "jeu-b", choice=[0])
    answer(live, "jeu-b")                                         # rien coché : rien d'enregistré, pas de signal
    assert sent == [{"k": "sub", "e": eid, "x": True, "u": live.ids["alice"]}]


# --------------------------------------------------------------------------- tableau de bord

def test_dashboard_is_for_teachers_only(live):
    login(live)
    assert live.get("/teacher/dashboard").status_code == 403
    assert live.get("/teacher/dashboard/fragment?class_id=1").status_code == 403
    assert read_stream(live, "/teacher/dashboard/stream")[0] == 403
    live.cookies.clear()
    assert read_stream(live, "/teacher/dashboard/stream")[0] == 403


def test_dashboard_shows_real_results_even_in_exam(live):
    eid = make_event(live, EventMode.examen)
    login(live)
    answer(live, "jeu-a", flag="<b>faux</b>")
    answer(live, "jeu-a", flag="FLAG_OK")
    answer(live, "jeu-b", choice=[0, 2])
    login(live, email="prof@exemple.org")
    page = live.get(f"/teacher/dashboard?event_id={eid}").text
    assert "Alice" in page and "Bob" in page and "Prof" not in page.split("<main")[1].split("Tableau de bord")[1]
    assert page.count('class="solved"') == 2 and "&lt;b&gt;faux&lt;/b&gt;" in page and "<b>faux</b>" not in page
    assert "<polyline" in page and "7 points cumulés" in page
    frag = live.get(f"/teacher/dashboard/fragment?event_id={eid}&class_id=").text
    assert "<html" not in frag and "Alice" in frag
    assert live.get("/teacher/dashboard/fragment").status_code == 404
    assert live.get("/teacher/dashboard?event_id=999").status_code == 404


def test_dashboard_defaults_to_running_event(live):
    make_event(live)
    login(live, email="prof@exemple.org")
    assert "Matrice" in live.get("/teacher/dashboard").text


def test_dashboard_flag_sharing_alert(live):
    cid = make_class(live, "alice", "bob")
    login(live)
    bob_flag = dynamic_flag("k" * 40, live.ids["bob"], "jeu-c", "X_")
    assert "Flag incorrect" in answer(live, "jeu-c", flag=bob_flag).text
    login(live, email="prof@exemple.org")
    page = live.get(f"/teacher/dashboard?class_id={cid}").text
    assert "Partage de flag" in page and "a soumis le flag de <strong>Bob</strong>" in page


# --------------------------------------------------------------------------- flux SSE

def test_teacher_stream_receives_signals_of_its_scope_only(live):
    eid = make_event(live)
    login(live, email="prof@exemple.org")
    hub = live.app.state.hub

    def unrelated():
        hub.dispatch(realtime.message("sub", user_id=live.ids["alice"], event_id=None))   # hors event
        hub.dispatch(realtime.message("sub", user_id=live.ids["prof"], event_id=eid))     # pas inscrit

    status, body = read_stream(live, f"/teacher/dashboard/stream?event_id={eid}", unrelated)
    assert status == 200 and body.startswith("retry: 5000") and ": ping" in body and "event: update" not in body

    status, body = read_stream(live, f"/teacher/dashboard/stream?event_id={eid}",
                               lambda: hub.dispatch(realtime.message("sub", user_id=live.ids["bob"], event_id=eid)))
    assert body.count("event: update") == 1
    status, body = read_stream(live, f"/teacher/dashboard/stream?event_id={eid}",
                               lambda: hub.dispatch(realtime.message("inst", user_id=live.ids["bob"])))
    assert "event: update" in body
    assert len(hub) == 0                                           # désabonné à la fin du flux


def test_signals_are_coalesced(live):
    eid = make_event(live)
    live.app.state.settings.sse_coalesce_teacher = 0.5
    login(live, email="prof@exemple.org")
    hub = live.app.state.hub

    def burst():
        for _ in range(50):
            hub.dispatch(realtime.message("sub", user_id=live.ids["bob"], event_id=eid))

    _, body = read_stream(live, f"/teacher/dashboard/stream?event_id={eid}", burst)
    assert body.count("event: update") == 1


def test_student_scoreboard_stream_never_relays_exam_activity(live):
    eid = make_event(live, EventMode.examen, emails=("bob@exemple.org",))
    login(live)
    hub = live.app.state.hub
    _, body = read_stream(live, "/scoreboard/stream", lambda: hub.dispatch(
        realtime.message("sub", user_id=live.ids["bob"], event_id=eid, exam=True)))
    assert "event: update" not in body
    _, body = read_stream(live, "/scoreboard/stream", lambda: hub.dispatch(
        realtime.message("sub", user_id=live.ids["bob"], event_id=None)))
    assert "event: update" in body
    assert read_stream(live, f"/scoreboard/stream?event_id={eid}")[0] == 403   # classement d'un examen


def test_student_in_exam_gets_no_scoreboard_stream(live):
    make_event(live, EventMode.examen)
    login(live)
    assert read_stream(live, "/scoreboard/stream")[0] == 403
    assert live.get("/scoreboard/fragment").status_code == 404


def test_scoreboard_fragment_and_empty_filters(live):
    login(live)
    answer(live, "jeu-a", flag="FLAG_OK")
    assert live.get("/scoreboard?class_id=&since=&until=&event_id=").status_code == 200   # « Toutes »
    frag = live.get("/scoreboard/fragment?class_id=&event_id=")
    assert frag.status_code == 200 and "Alice" in frag.text and "<html" not in frag.text
    assert 'data-live-stream="/scoreboard/stream"' in live.get("/scoreboard").text


def test_stream_limit_per_account(live):
    live.app.state.hub.max_per_user = 0
    login(live)
    assert read_stream(live, "/scoreboard/stream")[0] == 429


def test_stream_closes_when_session_is_revoked(live):
    live.app.state.settings.sse_recheck_seconds = 0.3
    login(live, email="prof@exemple.org")
    cid = make_class(live, "alice")

    def revoke():
        with db(live) as s:
            s.execute(delete(UserSession))
            s.commit()

    start = time.monotonic()
    _, body = read_stream(live, f"/teacher/dashboard/stream?class_id={cid}", revoke, delay=0.1)
    assert "event: close" in body and time.monotonic() - start < 1.4
