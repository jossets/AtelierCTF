from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import accounts
from app.config import Settings
from app.db import Base, make_engine, make_sessionmaker
from app.main import create_app
from app.models import ActivationToken, Membership, Role, User, UserSession, utcnow
from app.security import hash_password

PWD = "motdepasse-solide"


class FakeMailer:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append((to, subject, body))


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def _make(**overrides):
        url = f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"
        engine = make_engine(url)
        Base.metadata.create_all(engine)
        engine.dispose()
        settings = Settings(database_url=url, secret_key="k" * 40, **overrides)
        app = create_app(settings)
        base = settings.public_url or "http://testserver"
        client = TestClient(app, base_url=base, follow_redirects=False)
        client.__enter__()
        app.state.mailer = FakeMailer()
        clients.append(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


def db(client):
    return client.app.state.sessionmaker()


def add_user(client, email="alice@exemple.org", role=Role.student, password=PWD, name="Alice"):
    with db(client) as s:
        u = User(email=email, name=name, role=role, password_hash=hash_password(password) if password else None)
        s.add(u)
        s.commit()
        return u.id


def csrf(client):
    client.get("/login")
    name = "__Host-atelier_csrf" if client.app.state.settings.cookie_secure else "atelier_csrf"
    return client.cookies.get(name)


def login(client, email="alice@exemple.org", password=PWD, next="/"):
    return client.post("/login", data={"email": email, "password": password, "next": next,
                                       "csrf_token": csrf(client)})


# --------------------------------------------------------------------------- connexion

def test_login_logout_cycle(client):
    add_user(client)
    assert client.get("/api/me").status_code == 401
    assert client.get("/").headers["location"] == "/login?next=%2F"

    r = login(client, email="  ALICE@exemple.org ")
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert "atelier_session=" in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert "Domain" not in cookie
    assert client.get("/api/me").json()["email"] == "alice@exemple.org"
    assert "Alice" in client.get("/").text

    r = client.post("/logout", data={"csrf_token": csrf(client)})
    assert r.status_code == 303
    assert client.get("/api/me").status_code == 401
    with db(client) as s:
        assert s.scalar(select(UserSession)) is None


def test_session_token_not_stored_in_clear(client):
    add_user(client)
    login(client)
    token = client.cookies.get("atelier_session")
    with db(client) as s:
        stored = s.scalar(select(UserSession.token_hash))
    assert token and stored != token and len(stored) == 64


def test_login_requires_csrf_and_same_origin(client):
    add_user(client)
    csrf(client)
    r = client.post("/login", data={"email": "alice@exemple.org", "password": PWD})
    assert r.status_code == 403
    r = client.post("/login", data={"email": "alice@exemple.org", "password": PWD, "csrf_token": "x" * 43})
    assert r.status_code == 403
    r = client.post("/login", headers={"Origin": "http://lab.exemple.org"},
                    data={"email": "alice@exemple.org", "password": PWD, "csrf_token": csrf(client)})
    assert r.status_code == 403
    r = client.post("/login", headers={"Origin": "null"},        # ce qu'envoie un navigateur sous Referrer-Policy no-referrer
                    data={"email": "alice@exemple.org", "password": PWD, "csrf_token": csrf(client)})
    assert r.status_code == 403
    assert client.get("/api/me").status_code == 401
    # Navigateur : formulaire de la plateforme envoyé avec sa propre origine (en-tête toujours présent sur un POST).
    origin = str(client.base_url).rstrip("/")
    r = client.post("/login", headers={"Origin": origin},
                    data={"email": "alice@exemple.org", "password": PWD, "csrf_token": csrf(client)})
    assert r.status_code == 303 and client.get("/api/me").status_code == 200


def test_login_errors_are_generic(client):
    add_user(client)
    add_user(client, email="pasactive@exemple.org", password=None)
    texts = [login(client, password="mauvais-mdp").text,
             login(client, email="inconnu@exemple.org").text,
             login(client, email="pasactive@exemple.org", password="").text]
    assert all("E-mail ou mot de passe incorrect." in t for t in texts)


def test_login_rate_limit(client):
    add_user(client)
    for _ in range(10):
        assert login(client, password="mauvais-mdp").status_code == 400
    assert login(client).status_code == 429  # même le bon mot de passe est refusé pendant la fenêtre
    assert login(client, email="autre@exemple.org").status_code == 400  # autre compte : pas bloqué


@pytest.mark.parametrize("target,expected", [
    ("/account", "/account"), ("//evil.example", "/"), ("https://evil.example", "/"),
    ("/\\evil.example", "/"), ("", "/"),
])
def test_no_open_redirect(client, target, expected):
    add_user(client)
    assert login(client, next=target).headers["location"] == expected


def test_disabled_user_loses_session(client):
    uid = add_user(client)
    login(client)
    with db(client) as s:
        s.get(User, uid).is_active = False
        s.commit()
    assert client.get("/api/me").status_code == 401


def test_idle_and_absolute_expiry(client):
    add_user(client)
    login(client)
    with db(client) as s:
        sess = s.scalar(select(UserSession))
        sess.last_seen_at = utcnow() - timedelta(hours=25)
        s.commit()
    assert client.get("/api/me").status_code == 401

    login(client)
    with db(client) as s:
        sess = s.scalar(select(UserSession))
        sess.expires_at = utcnow() - timedelta(seconds=1)
        s.commit()
    assert client.get("/api/me").status_code == 401


# --------------------------------------------------------------------------- inscription

def test_register_with_join_code(client):
    with db(client) as s:
        cls = accounts.create_class(s, "BUT1 groupe A")
        s.commit()
        code, class_id = cls.join_code, cls.id
    form = {"name": "Bob", "email": "bob@exemple.org", "password": PWD, "password2": PWD}

    r = client.post("/register", data={**form, "code": "NOPE", "csrf_token": csrf(client)})
    assert r.status_code == 400 and "Code de classe inconnu" in r.text

    r = client.post("/register", data={**form, "code": code.lower(), "csrf_token": csrf(client)})
    assert r.status_code == 303
    assert client.get("/api/me").json()["role"] == "student"
    with db(client) as s:
        uid = s.scalar(select(User.id).where(User.email == "bob@exemple.org"))
        assert s.get(Membership, (uid, class_id)) is not None

    client.cookies.clear()
    r = client.post("/register", data={**form, "code": code, "csrf_token": csrf(client)})
    assert r.status_code == 400 and "existe déjà" in r.text


def test_register_rejects_weak_password(client):
    with db(client) as s:
        code = accounts.create_class(s, "C").join_code
        s.commit()
    r = client.post("/register", data={"name": "Bob", "email": "bob@exemple.org", "password": "court",
                                       "password2": "court", "code": code, "csrf_token": csrf(client)})
    assert r.status_code == 400 and "au moins 8" in r.text


# --------------------------------------------------------------------------- enseignant : import, liens

def teacher_client(client):
    add_user(client, email="prof@exemple.org", role=Role.teacher, name="Prof")
    login(client, email="prof@exemple.org")
    return {"X-CSRF-Token": csrf(client)}


def test_teacher_api_forbidden_to_students(client):
    add_user(client)
    login(client)
    r = client.get("/api/teacher/classes")
    assert r.status_code == 403
    r = client.post("/api/teacher/classes", json={"name": "X"}, headers={"X-CSRF-Token": csrf(client)})
    assert r.status_code == 403


def test_import_activate_and_link_reuse(client):
    h = teacher_client(client)
    r = client.post("/api/teacher/classes", json={"name": "CTF 2027"}, headers=h)
    assert r.status_code == 201
    class_id = r.json()["id"]
    assert client.post("/api/teacher/classes", json={"name": "CTF 2027"}, headers=h).status_code == 409

    roster = "Nom;Email\nDupont Jean;Jean.Dupont@exemple.org\n=HYPERLINK(\"x\");eve@exemple.org\n" \
             "Doublon;jean.dupont@exemple.org\nProf;prof@exemple.org\n"
    r = client.post(f"/api/teacher/classes/{class_id}/import?send_email=true", headers=h,
                    files={"file": ("liste.csv", roster.encode("utf-8-sig"), "text/csv")})
    assert r.status_code == 200, r.text
    rows = {row["email"]: row for row in r.json()["rows"]}
    assert set(rows) == {"jean.dupont@exemple.org", "eve@exemple.org", "prof@exemple.org"}
    assert rows["prof@exemple.org"]["status"] == "skipped_teacher" and rows["prof@exemple.org"]["link"] is None
    link = rows["jean.dupont@exemple.org"]["link"]
    assert link.startswith("http://testserver/activate/")
    assert r.json()["email_queued"] is True
    assert {m[0] for m in client.app.state.mailer.sent} == {"jean.dupont@exemple.org", "eve@exemple.org"}
    with db(client) as s:
        assert link.rsplit("/", 1)[1] not in {t.token_hash for t in s.scalars(select(ActivationToken))}

    # L'étudiant active son compte (nouveau navigateur)
    path = link.removeprefix("http://testserver")
    client.cookies.clear()
    r = client.get(path)
    assert r.status_code == 200 and "Jean" in r.text
    assert r.headers["referrer-policy"] == "same-origin"   # pas no-referrer : Origin: null sur les POST
    r = client.post(path, data={"password": PWD, "password2": PWD, "csrf_token": csrf(client)})
    assert r.status_code == 303
    assert client.get("/api/me").json()["email"] == "jean.dupont@exemple.org"

    # Lien à usage unique
    client.cookies.clear()
    assert client.get(path).status_code == 404
    r = client.post(path, data={"password": "autre-mdp-123", "password2": "autre-mdp-123", "csrf_token": csrf(client)})
    assert r.status_code == 404


def test_import_is_all_or_nothing(client):
    h = teacher_client(client)
    class_id = client.post("/api/teacher/classes", json={"name": "C"}, headers=h).json()["id"]
    r = client.post(f"/api/teacher/classes/{class_id}/import", headers=h,
                    files={"file": ("l.csv", b"Alice,alice@exemple.org\nBob,pas-un-email\n", "text/csv")})
    assert r.status_code == 422
    with db(client) as s:
        assert s.scalar(select(User).where(User.email == "alice@exemple.org")) is None


def test_import_requires_csrf_header(client):
    teacher_client(client)
    r = client.post("/api/teacher/classes/1/import",
                    files={"file": ("l.csv", b"A,a@exemple.org\n", "text/csv")}, data={"csrf_token": "x"})
    assert r.status_code == 403


def test_import_csv_export_neutralises_formulas(client):
    h = teacher_client(client)
    class_id = client.post("/api/teacher/classes", json={"name": "C"}, headers=h).json()["id"]
    r = client.post(f"/api/teacher/classes/{class_id}/import?format=csv", headers=h,
                    files={"file": ("l.csv", b"=1+2,eve@exemple.org\n", "text/csv")})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "'=1+2,eve@exemple.org,http://testserver/activate/" in r.text


def test_reissued_link_invalidates_previous_and_reset_revokes_sessions(client):
    uid = add_user(client)
    other = TestClient(client.app, follow_redirects=False)
    login(other)
    assert other.get("/api/me").status_code == 200

    h = teacher_client(client)
    first = client.post(f"/api/teacher/users/{uid}/reset-link", json={}, headers=h).json()
    second = client.post(f"/api/teacher/users/{uid}/reset-link", json={}, headers=h).json()
    assert first["purpose"] == "reset"
    assert client.get(first["link"].removeprefix("http://testserver")).status_code == 404

    path = second["link"].removeprefix("http://testserver")
    new = "nouveau-mdp-solide"
    client.cookies.clear()
    r = client.post(path, data={"password": new, "password2": new, "csrf_token": csrf(client)})
    assert r.status_code == 303
    assert other.get("/api/me").status_code == 401   # ancienne session coupée
    client.cookies.clear()
    assert login(client, password=PWD).status_code == 400
    assert login(client, password=new).status_code == 303


def test_change_password_keeps_current_session_only(client):
    add_user(client)
    other = TestClient(client.app, follow_redirects=False)
    login(other)
    login(client)
    new = "encore-un-mdp-1"
    r = client.post("/account/password", data={"current": PWD, "password": new, "password2": new,
                                                "csrf_token": csrf(client)})
    assert r.status_code == 200 and "Mot de passe modifié" in r.text
    assert client.get("/api/me").status_code == 200
    assert other.get("/api/me").status_code == 401


def test_platform_closed_blocks_students_only(client):
    add_user(client)
    student = TestClient(client.app, follow_redirects=False)
    login(student)
    h = teacher_client(client)
    assert client.post("/api/teacher/platform", json={"open": False}, headers=h).json() == {"open": False}
    assert student.get("/api/me").status_code == 403
    student.cookies.clear()
    assert login(student).status_code == 403
    assert client.get("/api/me").status_code == 200  # l'enseignant garde l'accès


# --------------------------------------------------------------------------- en-têtes, taille, production

def test_security_headers_and_body_limit(client):
    r = client.get("/login")
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    r = client.post("/login", content=b"x" * 2_100_000,
                    headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413


def test_prod_cookies_use_host_prefix(make_client):
    client = make_client(environment="prod", public_url="https://ctf.exemple.org/")
    add_user(client)
    r = login(client)
    assert r.status_code == 303
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-atelier_session=") and "Secure" in cookie and "Path=/" in cookie
    assert client.get("/api/me").status_code == 200
    r = client.post("/logout", headers={"Origin": "https://lab01.exemple.org"}, data={"csrf_token": csrf(client)})
    assert r.status_code == 403


def test_prod_requires_public_url():
    with pytest.raises(ValueError):
        Settings(environment="prod", secret_key="x" * 32)


# --------------------------------------------------------------------------- lecture CSV

def test_parse_roster_variants():
    rows, errors = accounts.parse_roster("nom,email\r\nA B,a@x.org\r\n\r\nc@x.org,C D\r\n".encode("utf-8-sig"))
    assert errors == [] and rows == [("A B", "a@x.org"), ("C D", "c@x.org")]
    rows, errors = accounts.parse_roster("Élève;e@x.org\n".encode("cp1252"))
    assert rows == [("Élève", "e@x.org")]
    rows, errors = accounts.parse_roster(b"seul@x.org\n")
    assert rows == [] and errors
