from datetime import timedelta

import pytest
from sqlalchemy import select

from app import accounts, play
from app.challenges import sync_challenges
from app.models import Challenge, Membership, Role, Solve, Submission, User, Visibility, utcnow
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401


@pytest.fixture
def challs(tmp_path):
    root = tmp_path / "challs"
    for d in ("jeu/a", "jeu/b", "jeu/c", "jeu/d", "quiz/q"):
        (root / d).mkdir(parents=True)
    (root / "jeu" / "set.yml").write_text("id: jeu\ntheme: T\nlabel: Mon jeu\n", encoding="utf-8")
    (root / "jeu" / "README.fr.md").write_text("Intro **gras** <script>alert(1)</script>", encoding="utf-8")
    (root / "jeu" / "doc.txt").write_text("pièce jointe", encoding="utf-8")
    (root / "secret.txt").write_text("hors du jeu", encoding="utf-8")
    (root / "jeu" / "a" / "challenge.yml").write_text(
        "id: jeu-a\ntitle: {fr: Flag, en: Flag EN}\npoints: 5\nvalidation: {type: flag, flag: FLAG_OK}\n"
        "hints: [{fr: Regarde bien}]\nfiles: [doc.txt, ../secret.txt]\n", encoding="utf-8")
    (root / "jeu" / "a" / "README.fr.md").write_text(
        "Va sur {{ box.main.url }} et lis [la doc](javascript:alert(1)).\n", encoding="utf-8")
    (root / "jeu" / "b" / "challenge.yml").write_text(
        "id: jeu-b\ntitle: {fr: QCM}\npoints: 2\nvalidation:\n  type: qcm\n  max_attempts: 2\n  choices:\n"
        "    - {text: Un, correct: true}\n    - {text: Deux, correct: false}\n    - {text: Trois, correct: true}\n",
        encoding="utf-8")
    (root / "jeu" / "c" / "challenge.yml").write_text(
        "id: jeu-c\ntitle: {fr: Dynamique}\npoints: 1\nvalidation: {type: flag, dynamic: true, prefix: X_}\n",
        encoding="utf-8")
    (root / "jeu" / "d" / "challenge.yml").write_text(
        "id: jeu-d\ntitle: {fr: Alternatives}\npoints: 3\n"
        "validation: {type: flag, flag: [Alt, AUTRE_FORME]}\n", encoding="utf-8")
    (root / "quiz" / "set.yml").write_text("id: quiz\nquiz: {duration: 240}\n", encoding="utf-8")
    (root / "quiz" / "q" / "challenge.yml").write_text(
        "id: quiz-q\ntitle: {fr: Q}\npoints: 1\nvalidation: {type: flag, flag: Z}\n", encoding="utf-8")
    return root


@pytest.fixture
def student(make_client, challs):  # noqa: F811
    client = make_client(challs_dir=challs)
    with db(client) as s:
        sync_challenges(s, challs)
    add_user(client)
    login(client)
    return client


def answer(client, cid, **data):
    return client.post(f"/c/{cid}/answer", data={**data, "csrf_token": csrf(client)})


def solves(client):
    with db(client) as s:
        return list(s.scalars(select(Solve)))


def test_pages_require_login(make_client, challs):  # noqa: F811
    client = make_client(challs_dir=challs)
    for path in ("/", "/sets/jeu", "/c/jeu-a", "/scoreboard", "/c/jeu-a/files/doc.txt"):
        assert client.get(path).status_code == 303


def test_catalogue_and_statement_rendering(student):
    home = student.get("/").text
    assert "Mon jeu" in home and "0/4" in home and "chronométré" in home
    page = student.get("/sets/jeu").text
    assert "<strong>gras</strong>" in page and "<script>alert(1)</script>" not in page  # HTML brut neutralisé
    ch = student.get("/c/jeu-a").text
    assert "⟨lancez l'instance⟩" in ch or "⟨lancez l&#39;instance⟩" in ch
    assert "href=\"javascript" not in ch  # lien refusé : reste du texte
    assert "FLAG_OK" not in ch and "Regarde bien" in ch
    assert student.get("/c/inconnu").status_code == 404
    assert student.get("/sets/inconnu").status_code == 404


def test_flag_flow_scores_once(student):
    r = answer(student, "jeu-a", flag="mauvais")
    assert "Flag incorrect" in r.text and solves(student) == []
    r = answer(student, "jeu-a", flag="  FLAG_OK ")
    assert "Bravo" in r.text and "+5 pt" in r.text
    assert [s.points for s in solves(student)] == [5]
    r = answer(student, "jeu-a", flag="FLAG_OK")
    assert "Déjà résolu" in r.text and len(solves(student)) == 1
    with db(student) as s:
        assert [x.correct for x in s.scalars(select(Submission).order_by(Submission.id))] == [False, True]
    assert "Votre score : <strong>5</strong>" in student.get("/").text


def test_flag_accepts_any_listed_alternative(student):
    assert "Flag incorrect" in answer(student, "jeu-d", flag="autre chose").text
    assert "Bravo" in answer(student, "jeu-d", flag="AUTRE_FORME").text
    assert [s.points for s in solves(student)] == [3]


def test_qcm_exact_set_and_max_attempts(student):
    assert "pas la bonne" in answer(student, "jeu-b", choice=[0]).text           # incomplet
    assert "pas la bonne" in answer(student, "jeu-b", choice=[0, 1, 2]).text     # trop
    assert "atteint" in answer(student, "jeu-b", choice=[0, 2]).text             # 2 essais épuisés
    assert solves(student) == []


def test_qcm_correct(student):
    assert "Bravo" in answer(student, "jeu-b", choice=[0, 2, 99]).text  # indice hors bornes ignoré
    assert [s.points for s in solves(student)] == [2]


def test_qcm_requires_a_choice(student):
    assert "Cochez" in answer(student, "jeu-b").text
    with db(student) as s:
        assert s.scalar(select(Submission)) is None


def test_blocked_challenges_cannot_be_answered(student):
    assert "Flag incorrect" in answer(student, "jeu-c", flag="X_1").text  # flag dynamique : recalculé
    assert "chronométré" in answer(student, "quiz-q", flag="Z").text
    assert solves(student) == []


def test_answer_needs_csrf(student):
    csrf(student)
    assert student.post("/c/jeu-a/answer", data={"flag": "FLAG_OK"}).status_code == 403
    assert solves(student) == []


def test_submission_rate_limit(student):
    for _ in range(15):
        answer(student, "jeu-a", flag="x")
    r = answer(student, "jeu-a", flag="FLAG_OK")
    assert r.status_code == 429 and solves(student) == []


def test_inactive_challenge_hidden(student):
    with db(student) as s:
        s.get(Challenge, "jeu-a").active = False
        s.commit()
    assert student.get("/c/jeu-a").status_code == 404
    assert answer(student, "jeu-a", flag="FLAG_OK").status_code == 404


def test_event_only_challenge_hidden(student):
    with db(student) as s:
        s.get(Challenge, "jeu-a").visibility = Visibility.event
        s.commit()
    assert student.get("/c/jeu-a").status_code == 404


def test_attachments_are_confined(student):
    r = student.get("/c/jeu-a/files/doc.txt")
    assert r.status_code == 200 and r.text == "pièce jointe"
    assert "attachment" in r.headers["content-disposition"]
    assert student.get("/c/jeu-a/files/../secret.txt").status_code == 404
    assert student.get("/c/jeu-a/files/%2e%2e/secret.txt").status_code == 404
    assert student.get("/c/jeu-a/files/inconnu.txt").status_code == 404
    assert student.get("/c/jeu-b/files/doc.txt").status_code == 404  # non déclaré par ce challenge


def test_locale_switch(student):
    assert student.post("/account/locale", data={"lang": "en", "csrf_token": csrf(student)}).status_code == 303
    assert "Flag EN" in student.get("/c/jeu-a").text
    assert student.post("/account/locale", data={"lang": "xx", "csrf_token": csrf(student)}).status_code == 400


def test_scoreboard_filters(student):
    answer(student, "jeu-a", flag="FLAG_OK")
    with db(student) as s:
        bob = User(email="bob@exemple.org", name="Bob", role=Role.student, password_hash="x")
        s.add(bob)
        s.flush()
        s.add(Solve(user_id=bob.id, challenge_id="jeu-b", event_id=None, points=2,
                    solved_at=utcnow() - timedelta(days=30)))
        cls = accounts.create_class(s, "G1")
        s.add(Membership(user_id=bob.id, class_id=cls.id))
        s.commit()
        class_id = cls.id
    with db(student) as s:
        rows = play.scoreboard(s)
        assert [(r["name"], r["score"], r["rank"]) for r in rows] == [("Alice", 5, 1), ("Bob", 2, 2)]
        assert [r["name"] for r in play.scoreboard(s, class_id=class_id)] == ["Bob"]
        assert [r["name"] for r in play.scoreboard(s, since=utcnow() - timedelta(days=1))] == ["Alice"]
    page = student.get(f"/scoreboard?class_id={class_id}").text
    assert "Bob" in page and "Alice" not in page.split("<table")[1]
    assert student.get("/scoreboard?since=pas-une-date").status_code == 200
