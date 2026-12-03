"""Events et mode examen (docs/specs.md §4)."""
from datetime import timedelta

from sqlalchemy import select

from app import events
from app.models import EventMode, Membership, NetworkPolicy, Role, SchoolClass, Solve, Submission, User, utcnow
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401
from tests.test_student import answer, challs, solves, student  # noqa: F401


def make_event(client, mode=EventMode.atelier, *, start=-1, end=2, challenge_ids=("jeu-a", "jeu-b"),
               emails=("alice@exemple.org",), policy=None, name="Event"):
    now = utcnow()
    with db(client) as s:
        ev = events.save_event(s, events.EventData(
            name=name, mode=mode, starts_at=now + timedelta(hours=start), ends_at=now + timedelta(hours=end),
            network_policy=policy, class_ids=[], user_emails=list(emails), challenge_ids=list(challenge_ids)))
        return ev.id


def test_event_scopes_visibility_and_scores(student):
    eid = make_event(student)
    home = student.get("/").text
    assert "Event" in home and "Mon jeu" in home and "0/2" in home          # seulement les 2 challenges listés
    assert student.get("/c/jeu-c").status_code == 404                        # hors liste
    assert "Bravo" in answer(student, "jeu-a", flag="FLAG_OK").text
    [solve] = solves(student)
    assert solve.event_id == eid and solve.points == 5
    with db(student) as s:
        assert s.scalar(select(Submission.event_id)) == eid
    assert "Votre score : <strong>5</strong>" in student.get("/").text


def test_event_points_are_separate_from_free_points(student):
    answer(student, "jeu-a", flag="FLAG_OK")                                  # hors event
    eid = make_event(student)
    assert "Déjà résolu" not in answer(student, "jeu-a", flag="FLAG_OK").text  # l'event repart de zéro
    assert sorted(s.event_id or 0 for s in solves(student)) == [0, eid]


def test_event_without_challenge_list_changes_nothing_visible(student):
    make_event(student, challenge_ids=())
    assert student.get("/c/jeu-c").status_code == 200
    assert "Flag incorrect" in answer(student, "jeu-c", flag="X_1").text


def test_inactive_or_foreign_events_are_ignored(student):
    make_event(student, start=1, end=3)                                       # pas commencé
    make_event(student, start=-3, end=-1)                                     # terminé
    add_user(student, email="bob@exemple.org", name="Bob")
    make_event(student, emails=("bob@exemple.org",))                          # autre étudiant
    assert student.get("/c/jeu-c").status_code == 200
    answer(student, "jeu-a", flag="FLAG_OK")
    assert solves(student)[0].event_id is None
    assert "À venir : Event" in student.get("/").text


def test_enrollment_by_class(student):
    with db(student) as s:
        cls = SchoolClass(name="G1")
        s.add(cls)
        s.flush()
        s.add(Membership(user_id=s.scalar(select(User.id)), class_id=cls.id))
        s.commit()
        cid = cls.id
        events.save_event(s, events.EventData(name="Par classe", mode=EventMode.atelier,
                                              starts_at=utcnow() - timedelta(hours=1),
                                              ends_at=utcnow() + timedelta(hours=1), class_ids=[cid],
                                              user_emails=[], challenge_ids=["jeu-a"]))
    assert "Par classe" in student.get("/").text
    assert student.get("/c/jeu-b").status_code == 404


def test_exam_hides_qcm_result_score_and_ranking(student):
    eid = make_event(student, EventMode.examen)
    home = student.get("/").text
    assert "Votre score" not in home and "masqués" in home
    assert "masqué" in student.get("/scoreboard").text

    r = answer(student, "jeu-b", choice=[0])                                  # faux, mais rien n'est dit
    assert "Réponse enregistrée" in r.text and "pas la bonne" not in r.text and "Bravo" not in r.text
    assert solves(student) == []
    assert "Réponse enregistrée" in answer(student, "jeu-b", choice=[0, 2]).text   # juste
    assert [(s.event_id, s.points) for s in solves(student)] == [(eid, 2)]
    page = student.get("/c/jeu-b").text
    assert "soumis" in page and "résolu" not in page and "checked" in page     # formulaire encore là, choix préremplis
    assert "tentative" not in page                                            # max_attempts ne s'applique pas
    assert "0/2" not in student.get("/").text or "1/2" in student.get("/").text

    for _ in range(3):                                                        # resoumissions illimitées
        answer(student, "jeu-b", choice=[1])
    assert solves(student) == []                                              # la dernière réponse compte
    answer(student, "jeu-b", choice=[0, 2])
    assert len(solves(student)) == 1
    with db(student) as s:
        assert s.scalar(select(Submission.id).where(Submission.event_id != eid)) is None


def test_exam_flags_are_still_validated_immediately(student):
    make_event(student, EventMode.examen)
    assert "Flag incorrect" in answer(student, "jeu-a", flag="non").text
    assert "Bravo" in answer(student, "jeu-a", flag="FLAG_OK").text


def test_exam_ends_and_results_become_visible(student):
    make_event(student, EventMode.examen, start=-3, end=-1)                   # terminé : retour au mode libre
    assert "pas la bonne" in answer(student, "jeu-b", choice=[0]).text


def test_event_scoreboard_depends_on_mode(student):
    atelier = make_event(student, name="Atelier")
    answer(student, "jeu-a", flag="FLAG_OK")
    page = student.get(f"/scoreboard?event_id={atelier}").text
    assert "Alice" in page and "Atelier" in page
    assert "Aucun point marqué" in student.get("/scoreboard").text              # classement hors event : vide
    with db(student) as s:
        ex = events.save_event(s, events.EventData(
            name="Examen", mode=EventMode.examen, starts_at=utcnow() + timedelta(hours=5),
            ends_at=utcnow() + timedelta(hours=6), class_ids=[], user_emails=["alice@exemple.org"], challenge_ids=[]))
    assert student.get(f"/scoreboard?event_id={ex.id}").status_code == 404     # examen : jamais pour un étudiant


def test_event_network_policy_override(student):
    make_event(student, policy=NetworkPolicy.internet)
    with db(student) as s:
        user = s.scalar(select(User))
        assert events.network_policy_override(events.active_event(s, user)) == "internet"
        assert events.network_policy_override(None) is None


# --------------------------------------------------------------------------- API enseignant

def as_teacher(client):
    add_user(client, email="prof@exemple.org", role=Role.teacher, name="Prof")
    login(client, email="prof@exemple.org")
    return {"X-CSRF-Token": csrf(client)}


def payload(**kw):
    now = utcnow()
    return {"name": "Examen R501", "mode": "examen", "starts_at": (now - timedelta(hours=1)).isoformat(),
            "ends_at": (now + timedelta(hours=2)).isoformat(), "challenge_ids": ["jeu-a", "jeu-b"],
            "user_emails": ["alice@exemple.org"], **kw}


def test_teacher_event_crud_and_validation(student):
    h = as_teacher(student)
    r = student.post("/api/teacher/events", json=payload(), headers=h)
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["mode"] == "examen" and ev["state"] == "running" and ev["challenge_ids"] == ["jeu-a", "jeu-b"]

    bad = payload(ends_at=(utcnow() - timedelta(hours=5)).isoformat())
    assert student.post("/api/teacher/events", json=bad, headers=h).status_code == 422
    assert student.post("/api/teacher/events", json=payload(challenge_ids=["nope"]), headers=h).status_code == 422
    assert student.post("/api/teacher/events", json=payload(user_emails=["x@y.z"]), headers=h).status_code == 422
    assert student.post("/api/teacher/events", json=payload(class_ids=[999]), headers=h).status_code == 422

    r = student.put(f"/api/teacher/events/{ev['id']}", json=payload(name="Renommé", challenge_ids=["jeu-a"]), headers=h)
    assert r.json()["name"] == "Renommé" and r.json()["challenge_ids"] == ["jeu-a"]
    assert student.get("/api/teacher/events").json()[0]["name"] == "Renommé"
    assert student.delete(f"/api/teacher/events/{ev['id']}", headers=h).status_code == 204
    assert student.get(f"/api/teacher/events/{ev['id']}").status_code == 404


def test_students_cannot_use_event_api(student):
    assert student.get("/api/teacher/events").status_code == 403
    assert student.post("/api/teacher/events", json=payload(), headers={"X-CSRF-Token": csrf(student)}).status_code == 403


def test_event_with_answers_cannot_be_deleted_and_results_show_real_scores(student):
    eid = make_event(student, EventMode.examen)
    answer(student, "jeu-a", flag="FLAG_OK")
    answer(student, "jeu-b", choice=[0, 2])
    h = as_teacher(student)
    assert student.delete(f"/api/teacher/events/{eid}", headers=h).status_code == 409

    data = student.get(f"/api/teacher/events/{eid}/results").json()
    [row] = data["rows"]
    assert row["email"] == "alice@exemple.org" and row["score"] == 7 and row["solved"] == 2 and row["attempts"] == 2
    assert data["challenges"] == ["jeu-a", "jeu-b"]


def test_csv_export_neutralises_formulas(student):
    eid = make_event(student)
    answer(student, "jeu-a", flag="FLAG_OK")
    with db(student) as s:
        s.scalar(select(User).where(User.email == "alice@exemple.org")).name = "=HYPERLINK(1)"
        s.commit()
    h = as_teacher(student)
    r = student.get(f"/api/teacher/events/{eid}/export.csv", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.lstrip("﻿").strip().splitlines()
    assert lines[0] == ("nom,email,classe,score,nb_resolus,jeu-a resolu,jeu-a horodatage,jeu-a tentatives,"
                        "jeu-b resolu,jeu-b horodatage,jeu-b tentatives")
    assert lines[1].startswith("'=HYPERLINK(1),alice@exemple.org,,5,1,1,20") and lines[1].endswith("Z,1,0,,0")
