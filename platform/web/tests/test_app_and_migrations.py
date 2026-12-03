from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.config import Settings
from app.db import Base, make_engine, make_sessionmaker
from app.challenges import sync_challenges
from app.main import create_app
from app.models import User
from app.security import hash_password

WEB_DIR = Path(__file__).resolve().parents[1]


def alembic_config(url: str) -> Config:
    cfg = Config(str(WEB_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(WEB_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_migrations_match_models(tmp_path):
    """Après `alembic upgrade head`, le schéma est identique à celui des modèles (aucune migration oubliée)."""
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
        tables = set(inspect(conn).get_table_names())
    assert diffs == []
    assert {"users", "solves", "quiz_attempts", "alembic_version"} <= tables
    command.downgrade(cfg, "base")
    engine.dispose()


def test_healthz_and_challenge_list(tmp_path):
    url = f"sqlite:///{(tmp_path / 'app.db').as_posix()}"
    command.upgrade(alembic_config(url), "head")
    settings = Settings(database_url=url, secret_key="x")

    # Un jeu minimal en base
    (tmp_path / "jeu" / "a").mkdir(parents=True)
    (tmp_path / "jeu" / "set.yml").write_text("id: jeu\n", encoding="utf-8")
    (tmp_path / "jeu" / "a" / "challenge.yml").write_text(
        "id: jeu-a\ntitle: {fr: A}\npoints: 3\nvalidation: {type: flag, flag: SECRET}\n", encoding="utf-8")
    engine = make_engine(url)
    with make_sessionmaker(engine)() as s:
        sync_challenges(s, tmp_path)
    engine.dispose()

    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/api/challenges").status_code == 401  # authentification requise
        with client.app.state.sessionmaker() as s:
            s.add(User(email="e@x.org", name="E", password_hash=hash_password("motdepasse")))
            s.commit()
        client.get("/login")
        client.post("/login", data={"email": "e@x.org", "password": "motdepasse",
                                    "csrf_token": client.cookies.get("atelier_csrf")})
        data = client.get("/api/challenges").json()
        assert data == [{"id": "jeu-a", "set": "jeu", "title": {"fr": "A"}, "category": "", "points": 3, "type": "flag"}]
        assert "SECRET" not in client.get("/api/challenges").text  # le flag ne sort jamais


def test_prod_requires_long_secret():
    import pytest
    with pytest.raises(ValueError):
        Settings(environment="prod", secret_key="court", public_url="https://ctf.exemple.org")
    assert Settings(environment="prod", secret_key="x" * 32, public_url="https://ctf.exemple.org")
