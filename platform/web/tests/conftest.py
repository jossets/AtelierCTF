import os
import sys
from pathlib import Path

import pytest

# Variables posées avant tout import de l'application.
os.environ.setdefault("ATELIER_SECRET_KEY", "cle-de-test-uniquement")
os.environ["ATELIER_DATABASE_URL"] = "sqlite://"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import models  # noqa: E402,F401
from app.db import Base, make_engine, make_sessionmaker  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def engine():
    eng = make_engine("sqlite://")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    with make_sessionmaker(engine)() as s:
        yield s


@pytest.fixture
def challs_dir():
    d = REPO_ROOT / "challs"
    if not (d / "ctf-demo" / "text" / "set.yml").is_file():
        pytest.skip("challs/ n'a pas encore été converti par cfg2yml")
    return d
