"""Questionnaires chronométrés (docs/specs.md §5.5)."""
import time
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app import events, quiz
from app.challenges import sync_challenges
from app.models import EventMode, QuizAttempt, QuizState, Role, Solve, Submission, User, utcnow
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401


@pytest.fixture
def qchalls(tmp_path):
    root = tmp_path / "challs"
    for d in ("qz/q1", "qz/q2", "qz/q3"):
        (root / d).mkdir(parents=True)
    (root / "qz" / "set.yml").write_text("id: qz\nlabel: Quiz réseau\nquiz: {duration: 240}\n", encoding="utf-8")
    (root / "qz" / "README.fr.md").write_text("Présentation du questionnaire.", encoding="utf-8")
    (root / "qz" / "annexe.txt").write_text("annexe", encoding="utf-8")
    (root / "qz" / "q1" / "challenge.yml").write_text(
        "id: qz-1\ntitle: {fr: Ports}\npoints: 2\nfiles: [annexe.txt]\nvalidation:\n  type: qcm\n"
        "  question: {fr: 'Port de SSH ?'}\n  choices:\n"
        "    - {text: '22', correct: true}\n    - {text: '80', correct: false}\n", encoding="utf-8")
    (root / "qz" / "q2" / "challenge.yml").write_text(
        "id: qz-2\ntitle: {fr: Couches}\npoints: 3\nvalidation:\n  type: qcm\n  choices:\n"
        "    - {text: TCP, correct: true}\n    - {text: HTTP, correct: false}\n    - {text: UDP, correct: true}\n",
        encoding="utf-8")
    (root / "qz" / "q3" / "challenge.yml").write_text(
        "id: qz-3\ntitle: {fr: Flag}\npoints: 5\nvalidation: {type: flag, flag: SECRET_QUIZ}\n", encoding="utf-8")
    return root


@pytest.fixture
def q(make_client, qchalls):  # noqa: F811
    client = make_client(challs_dir=qchalls, quiz_sweep_interval=0, quiz_grace_seconds=5)
    with db(client) as s:
        sync_challenges(s, qchalls)
    client.uid = add_user(client)
    login(client)
    return client


def start(client):
    return client.post("/sets/qz/quiz/start", data={"csrf_token": csrf(client)})


def save(client, json=True, **fields):
    headers = {"Accept": "application/json"} if json else {}
    return client.post("/sets/qz/quiz/save", data={**fields, "csrf_token": csrf(client)}, headers=headers)


def submit(client, **fields):
    return client.post("/sets/qz/quiz/submit", data={**fields, "csrf_token": csrf(client)})


def attempts(client):
    with db(client) as s:
        return list(s.scalars(select(QuizAttempt).order_by(QuizAttempt.id)))


def move_deadline(client, seconds_from_now):
    with db(client) as s:
        s.execute(update(QuizAttempt).values(deadline_at=utcnow() + timedelta(seconds=seconds_from_now)))
        s.commit()


def points(client):
    with db(client) as s:
        return sorted((x.challenge_id, x.points) for x in s.scalars(select(Solve)))


# --------------------------------------------------------------------------- avant le démarrage

def test_questions_are_hidden_until_start(q):
    page = q.get("/sets/qz").text
    assert "Démarrer" in page and "Présentation du questionnaire" in page and "3 questions" in page
    assert "Port de SSH" not in page and "Couches" not in page
    assert q.get("/c/qz-1").headers["location"] == "/sets/qz"            # pas d'accès direct à l'énoncé
    assert q.get("/c/qz-1/files/annexe.txt").status_code == 404           # ni aux pièces jointes
    assert "chronométré" in q.post("/c/qz-1/answer", data={"choice": 0, "csrf_token": csrf(q)}).text
    assert attempts(q) == []
    assert save(q).status_code == 404


def test_start_is_single_and_keeps_the_deadline(q):
    assert start(q).status_code == 303
    [a] = attempts(q)
    assert a.state == QuizState.started
    assert 235 <= (a.deadline_at - a.started_at).total_seconds() <= 240
    start(q)
    assert [x.deadline_at for x in attempts(q)] == [a.deadline_at]       # le chrono ne repart jamais
    page = q.get("/sets/qz").text
    assert "Port de SSH" in page and 'data-deadline="' in page and "quiz.js" in page and "Valider le questionnaire" in page
    assert q.get("/c/qz-1/files/annexe.txt").status_code == 200


# --------------------------------------------------------------------------- réponses et validation

def test_autosave_then_submit_in_atelier_mode(q):
    start(q)
    r = save(q, **{"q.qz-1": "0", "q.qz-2": ["0", "2", "9"], "f.qz-3": " faux ", "q.inconnu": "1"})
    assert r.status_code == 200 and r.json()["saved"] is True
    assert attempts(q)[0].answers == {"qz-1": [0], "qz-2": [0, 2], "qz-3": "faux"}
    assert 'value="faux"' in q.get("/sets/qz").text and "checked" in q.get("/sets/qz").text   # rechargement : rien de perdu

    assert submit(q, **{"q.qz-1": "0", "q.qz-2": ["0", "2"], "f.qz-3": "faux"}).status_code == 303
    [a] = attempts(q)
    assert a.state == QuizState.submitted and a.submitted_at is not None
    assert points(q) == [("qz-1", 2), ("qz-2", 3)]
    with db(q) as s:
        assert sorted((x.challenge_id, x.correct) for x in s.scalars(select(Submission))) == [
            ("qz-1", True), ("qz-2", True), ("qz-3", False)]
    page = q.get("/sets/qz").text
    assert "Score : <strong>5</strong>" in page and "✗" in page and "SECRET_QUIZ" not in page

    assert save(q, **{"f.qz-3": "SECRET_QUIZ"}).status_code == 409        # figé
    submit(q, **{"f.qz-3": "SECRET_QUIZ"})
    start(q)
    assert len(attempts(q)) == 1 and points(q) == [("qz-1", 2), ("qz-2", 3)]


def test_finalize_is_idempotent(q):
    start(q)
    save(q, **{"q.qz-1": "0"})
    [a] = attempts(q)
    with db(q) as s:
        assert quiz.finalize(s, a.id, auto=False, secret="k" * 40) is not None
        assert quiz.finalize(s, a.id, auto=True, secret="k" * 40) is None
    assert points(q) == [("qz-1", 2)] and attempts(q)[0].state == QuizState.submitted


def test_grace_period_then_refusal(q):
    start(q)
    move_deadline(q, -2)                                                  # échu depuis 2 s : dans la grâce (5 s)
    assert save(q, **{"q.qz-1": "0"}).status_code == 200
    move_deadline(q, -6)                                                  # au-delà de la grâce
    assert save(q, **{"q.qz-1": "1"}).status_code == 409
    assert attempts(q)[0].answers == {"qz-1": [0]}


def test_late_submit_keeps_last_saved_answers(q):
    start(q)
    save(q, **{"q.qz-1": "0"})
    move_deadline(q, -10)
    submit(q, **{"q.qz-1": "1", "f.qz-3": "SECRET_QUIZ"})                 # trop tard : ignoré
    [a] = attempts(q)
    assert a.state == QuizState.auto_submitted and a.answers == {"qz-1": [0]}
    assert points(q) == [("qz-1", 2)]


def test_sweep_validates_abandoned_quizzes(q):
    start(q)
    save(q, **{"q.qz-2": ["0", "2"]})
    q.cookies.clear()                                                     # l'étudiant a fermé son navigateur
    move_deadline(q, -3)
    with db(q) as s:
        assert quiz.sweep(s, secret="k" * 40, grace=5) == []              # encore dans la grâce
    move_deadline(q, -6)
    with db(q) as s:
        [done] = quiz.sweep(s, secret="k" * 40, grace=5)
    assert done.user_id == q.uid and not done.exam
    assert attempts(q)[0].state == QuizState.auto_submitted and points(q) == [("qz-2", 3)]


def test_viewing_the_page_after_deadline_validates(q):
    start(q)
    save(q, **{"f.qz-3": "SECRET_QUIZ"})
    move_deadline(q, -6)
    page = q.get("/sets/qz").text
    assert "validé automatiquement" in page and points(q) == [("qz-3", 5)]


def test_background_sweeper_runs(make_client, qchalls):  # noqa: F811
    client = make_client(challs_dir=qchalls, quiz_sweep_interval=0.1, quiz_grace_seconds=0)
    with db(client) as s:
        sync_challenges(s, qchalls)
    add_user(client)
    login(client)
    start(client)
    move_deadline(client, -1)
    for _ in range(50):
        if attempts(client)[0].state == QuizState.auto_submitted:
            break
        time.sleep(0.1)
    assert attempts(client)[0].state == QuizState.auto_submitted


# --------------------------------------------------------------------------- events et examen

def make_event(client, mode, minutes=60):
    with db(client) as s:
        return events.save_event(s, events.EventData(
            name="Exam", mode=mode, starts_at=utcnow() - timedelta(minutes=5),
            ends_at=utcnow() + timedelta(minutes=minutes), class_ids=[], user_emails=["alice@exemple.org"],
            challenge_ids=["qz-1", "qz-2", "qz-3"])).id


def test_exam_hides_quiz_results(q):
    eid = make_event(q, EventMode.examen)
    start(q)
    assert attempts(q)[0].event_id == eid
    submit(q, **{"q.qz-1": "0", "f.qz-3": "faux"})
    page = q.get("/sets/qz").text
    assert "soumises" in page and "Score" not in page and "✗" not in page and "✔" not in page
    assert points(q) == [("qz-1", 2)]                                     # le point est bien compté
    with db(q) as s:
        assert s.scalar(select(Solve.event_id)) == eid


def test_deadline_is_capped_by_event_end(q):
    make_event(q, EventMode.examen, minutes=2)
    start(q)
    [a] = attempts(q)
    assert (a.deadline_at - a.started_at).total_seconds() <= 121


def test_cannot_start_when_event_is_ending(q):
    with db(q) as s:
        events.save_event(s, events.EventData(
            name="Fin", mode=EventMode.examen, starts_at=utcnow() - timedelta(minutes=5),
            ends_at=utcnow() + timedelta(seconds=3), class_ids=[], user_emails=["alice@exemple.org"],
            challenge_ids=["qz-1"]))
    r = start(q)
    assert r.status_code == 409 and "trop tard" in r.text and attempts(q) == []


def test_free_and_event_attempts_are_separate(q):
    start(q)
    submit(q, **{"q.qz-1": "0"})
    make_event(q, EventMode.atelier)
    assert "Démarrer" in q.get("/sets/qz").text                          # nouvelle tentative dans l'event
    start(q)
    assert [a.event_id is None for a in attempts(q)] == [True, False]


# --------------------------------------------------------------------------- enseignant

def test_teacher_reset_and_dashboard(q):
    start(q)
    submit(q, **{"q.qz-1": "0"})
    add_user(q, email="prof@exemple.org", role=Role.teacher, name="Prof")
    login(q, email="prof@exemple.org")
    h = {"X-CSRF-Token": csrf(q)}
    with db(q) as s:
        from app.models import Membership, SchoolClass
        cls = SchoolClass(name="G1")
        s.add(cls)
        s.flush()
        s.add(Membership(user_id=q.uid, class_id=cls.id))
        s.commit()
        cid = cls.id
    page = q.get(f"/teacher/dashboard?class_id={cid}").text
    assert "Questionnaires chronométrés" in page and "Quiz réseau" in page and "validé" in page

    assert q.post("/api/teacher/quiz/reset", json={"set_id": "nope", "user_ids": [q.uid]}, headers=h).status_code == 404
    r = q.post("/api/teacher/quiz/reset", json={"set_id": "qz", "class_id": cid}, headers=h)
    assert r.json() == {"archived": 1, "users": 1}
    [a] = attempts(q)
    assert a.archived_at is not None and a.answers == {"qz-1": [0]}       # historique conservé
    assert points(q) == []

    login(q)
    assert "Démarrer" in q.get("/sets/qz").text
    start(q)
    assert len(attempts(q)) == 2


def test_reset_during_attempt_stops_it(q):
    start(q)
    save(q, **{"q.qz-1": "0"})
    with db(q) as s:
        teacher = User(email="p@e.org", name="P", role=Role.teacher)
        s.add(teacher)
        s.commit()
        assert quiz.reset(s, teacher, "qz", [q.uid], None) == 1
    assert save(q, **{"q.qz-1": "1"}).status_code == 404
    with db(q) as s:
        assert quiz.sweep(s, secret="k" * 40, grace=0) == []              # jamais corrigée


def test_students_cannot_reset(q):
    assert q.post("/api/teacher/quiz/reset", json={"set_id": "qz", "user_ids": [q.uid]},
                  headers={"X-CSRF-Token": csrf(q)}).status_code == 403
