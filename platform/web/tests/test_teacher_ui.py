"""Interface enseignant (pages HTML)."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import events
from app.models import Event, EventMode, Membership, QuizAttempt, Role, SchoolClass, Solve, User, utcnow
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401
from tests.test_quiz import qchalls  # noqa: F401
from app.challenges import sync_challenges


@pytest.fixture
def t(make_client, qchalls):  # noqa: F811
    client = make_client(challs_dir=qchalls, quiz_sweep_interval=0)
    with db(client) as s:
        sync_challenges(s, qchalls)
    client.sid = add_user(client)
    add_user(client, email="prof@exemple.org", role=Role.teacher, name="Prof")
    login(client, email="prof@exemple.org")
    return client


def form(client, path, **data):
    return client.post(path, data={**data, "csrf_token": csrf(client)})


def local(delta_hours):
    return (utcnow() + timedelta(hours=delta_hours)).strftime("%Y-%m-%dT%H:%M")


def test_pages_are_for_teachers_only(t):
    login(t)  # étudiant
    for path in ("/teacher", "/teacher/events", "/teacher/events/new", "/teacher/quiz", "/teacher/classes/1"):
        assert t.get(path).status_code == 403, path
    assert form(t, "/teacher/platform", open="0").status_code == 403
    t.cookies.clear()
    assert t.get("/teacher").status_code == 303


def test_forms_require_csrf(t):
    assert t.post("/teacher/platform", data={"open": "0"}).status_code == 403
    assert t.post("/teacher/classes", data={"name": "X"}).status_code == 403


def test_home_platform_and_policy(t):
    page = t.get("/teacher").text
    assert "ouvert" in page and "Nouvelle classe" in page
    assert form(t, "/teacher/platform", open="0").headers["location"] == "/teacher?ok=platform"
    assert "fermé" in t.get("/teacher").text
    assert t.get("/api/teacher/platform").json() == {"open": False}
    form(t, "/teacher/platform", open="1")
    assert t.get("/api/teacher/platform").json() == {"open": True}
    assert form(t, "/teacher/network-policy", policy="nimporte").status_code == 400
    form(t, "/teacher/network-policy", policy="internet")
    assert 'value="internet" selected' in t.get("/teacher?ok=policy").text
    assert "prochaines instances" in t.get("/teacher?ok=policy").text
    assert "<script>" not in t.get("/teacher?ok=<script>").text            # le message vient d'un code, jamais reflété


def test_class_import_join_code_and_links(t):
    r = form(t, "/teacher/classes", name="BUT2 G1")
    assert r.status_code == 303
    cid = int(r.headers["location"].split("?")[0].rsplit("/", 1)[1])
    assert form(t, "/teacher/classes", name="BUT2 G1").status_code == 409   # doublon
    page = t.get(f"/teacher/classes/{cid}").text
    assert "BUT2 G1" in page and "Code de classe" in page

    form(t, f"/teacher/classes/{cid}/join-code", action="off")
    assert "Aucun code" in t.get(f"/teacher/classes/{cid}").text
    assert form(t, f"/teacher/classes/{cid}/join-code", action="x").status_code == 400
    form(t, f"/teacher/classes/{cid}/join-code", action="on")

    csv = "nom,email\nAda Lovelace,ada@exemple.org\nBob,bob@exemple.org\n".encode()
    url = f"/teacher/classes/{cid}/import?csrf_token={csrf(t)}"
    assert t.post(f"/teacher/classes/{cid}/import", files={"file": ("e.csv", csv, "text/csv")}).status_code == 403
    assert t.post(url + "x", files={"file": ("e.csv", csv, "text/csv")}).status_code == 403
    r = t.post(url, files={"file": ("e.csv", csv, "text/csv")})
    assert r.status_code == 200 and "2 lignes traitées" in r.text and "/activate/" in r.text
    with db(t) as s:
        assert s.scalar(select(Membership).where(Membership.class_id == cid).limit(1)) is not None
    bad = t.post(url, files={"file": ("e.csv", b"nom,email\nSans mail,pas-un-mail\n", "text/csv")})
    assert bad.status_code == 422 and "Import annulé" in bad.text

    with db(t) as s:
        uid = s.scalar(select(User.id).where(User.email == "ada@exemple.org"))
    link = form(t, f"/teacher/users/{uid}/reset-link", back=cid)
    assert link.status_code == 200 and "Lien d&#39;activation" in link.text and "/activate/" in link.text
    assert "pas encore activé" in t.get(f"/teacher/classes/{cid}").text
    assert t.get("/teacher/classes/999").status_code == 404


def test_event_create_edit_delete(t):
    assert "Nouvel event" in t.get("/teacher/events/new").text and "Ports" in t.get("/teacher/events/new").text
    with db(t) as s:
        cls = SchoolClass(name="G1")
        s.add(cls)
        s.commit()
        cid = cls.id
    data = {"name": "Examen R501", "mode": "examen", "starts_at": local(-1), "ends_at": local(2), "network_policy": "isolated",
            "class_id": str(cid), "emails": "alice@exemple.org", "challenge_id": ["qz-1", "qz-3"]}
    r = t.post("/teacher/events/save", data={**data, "csrf_token": csrf(t)})
    assert r.status_code == 303 and r.headers["location"].endswith("?ok=event")
    eid = int(r.headers["location"].split("?")[0].rsplit("/", 1)[1])
    with db(t) as s:
        e = s.get(Event, eid)
        ev = events.event_summary(s, e)
        assert e.mode == EventMode.examen and ev["class_ids"] == [cid] and ev["challenge_ids"] == ["qz-1", "qz-3"]
        assert ev["user_emails"] == ["alice@exemple.org"] and ev["network_policy"] == "isolated"
    page = t.get(f"/teacher/events/{eid}").text
    assert 'value="Examen R501"' in page and "alice@exemple.org" in page and "Event enregistré" not in page
    assert page.count("checked") >= 3                                       # classe + 2 challenges

    r = t.post("/teacher/events/save", data={**data, "event_id": str(eid), "name": "Renommé", "challenge_id": ["qz-2"],
                                             "csrf_token": csrf(t)})
    assert r.status_code == 303
    with db(t) as s:
        assert s.get(Event, eid).name == "Renommé"
        assert events.event_summary(s, s.get(Event, eid))["challenge_ids"] == ["qz-2"]

    assert form(t, f"/teacher/events/{eid}/delete").headers["location"] == "/teacher/events?ok=deleted"
    assert "Renommé" not in t.get("/teacher/events").text


def test_event_form_errors_keep_the_input(t):
    bad = {"name": "Mal fini", "mode": "atelier", "starts_at": local(3), "ends_at": local(1),
           "emails": "inconnu@exemple.org", "challenge_id": ["qz-1"]}
    r = t.post("/teacher/events/save", data={**bad, "csrf_token": csrf(t)})
    assert r.status_code == 422 and "La fin doit suivre le début" in r.text and 'value="Mal fini"' in r.text
    r = t.post("/teacher/events/save", data={**bad, "ends_at": local(5), "csrf_token": csrf(t)})
    assert r.status_code == 422 and "inconnu@exemple.org" in r.text
    r = t.post("/teacher/events/save", data={**bad, "mode": "piège", "csrf_token": csrf(t)})
    assert r.status_code == 422
    r = t.post("/teacher/events/save", data={**bad, "starts_at": "pas une date", "csrf_token": csrf(t)})
    assert r.status_code == 422 and "Date invalide" in r.text
    r = t.post("/teacher/events/save", data={**bad, "name": "<script>alert(1)</script>", "csrf_token": csrf(t)})
    assert "<script>alert(1)</script>" not in r.text
    with db(t) as s:
        assert s.scalar(select(Event)) is None
    assert t.get("/teacher/events/999").status_code == 404


def test_event_with_answers_cannot_be_deleted_from_ui(t):
    with db(t) as s:
        eid = events.save_event(s, events.EventData(
            name="E", mode=EventMode.atelier, starts_at=utcnow() - timedelta(hours=1), ends_at=utcnow() + timedelta(hours=1),
            class_ids=[], user_emails=["alice@exemple.org"], challenge_ids=["qz-3"])).id
    login(t)
    t.post("/c/qz-3/answer", data={"flag": "x", "csrf_token": csrf(t)})     # redirigé : jeu chronométré
    from tests.test_events import answer  # noqa: F401
    with db(t) as s:
        from app.models import Submission, SubmissionKind
        s.add(Submission(user_id=t.sid, challenge_id="qz-3", event_id=eid, kind=SubmissionKind.flag, correct=False, answer="x"))
        s.commit()
    login(t, email="prof@exemple.org")
    r = form(t, f"/teacher/events/{eid}/delete")
    assert r.status_code == 409 and "déjà reçu des réponses" in r.text


def test_quiz_reset_page(t):
    assert "Quiz réseau" in t.get("/teacher/quiz").text
    login(t)
    t.post("/sets/qz/quiz/start", data={"csrf_token": csrf(t)})
    login(t, email="prof@exemple.org")
    assert "<td class=\"num\">1</td>" in t.get("/teacher/quiz").text
    assert form(t, "/teacher/quiz/reset", set_id="qz").status_code == 422                       # personne désigné
    assert form(t, "/teacher/quiz/reset", set_id="qz", emails="nul@exemple.org").status_code == 422
    assert form(t, "/teacher/quiz/reset", set_id="nope", emails="alice@exemple.org").status_code == 404
    r = form(t, "/teacher/quiz/reset", set_id="qz", emails="alice@exemple.org", class_id="", event_id="")
    assert r.headers["location"] == "/teacher/quiz?ok=reset"
    with db(t) as s:
        [a] = s.scalars(select(QuizAttempt))
        assert a.archived_at is not None and a.archived_by is not None
    assert "Questionnaire réinitialisé" in t.get("/teacher/quiz?ok=reset").text


def test_teacher_nav_and_api_exports(t):
    assert 'href="/teacher"' in t.get("/teacher").text
    with db(t) as s:
        cls = SchoolClass(name="G1")
        s.add(cls)
        s.flush()
        s.add(Membership(user_id=t.sid, class_id=cls.id))
        s.commit()
        cid = cls.id
    r = t.get(f"/api/teacher/classes/{cid}/export.csv")
    assert r.status_code == 200 and r.text.lstrip(chr(0xFEFF)).startswith("nom,email,classe,score,nb_resolus")
    assert "alice@exemple.org" in r.text and "G1" in r.text
    assert t.get("/api/teacher/classes/999/export.csv").status_code == 404
