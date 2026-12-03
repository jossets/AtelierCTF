import shutil

import yaml
from sqlalchemy import select

from app.challenges import read_readme, sync_challenges
from app.models import Challenge, ChallengeSet, ValidationType


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_set(root, name="jeu", challenges=("a", "b")):
    write(root / name / "set.yml", yaml.dump({"id": name, "category": "Cat", "quiz": {"duration": 240}}))
    write(root / name / "README.fr.md", "intro")
    for i, c in enumerate(challenges, 1):
        write(root / name / c / "challenge.yml", yaml.dump({
            "id": f"{name}-{c}", "title": {"fr": c.upper()}, "category": "Cat", "points": i, "order": i * 10,
            "validation": {"type": "flag", "flag": "SECRET"}}))
        write(root / name / c / "README.fr.md", f"énoncé {c}")


def test_sync_create_update_deactivate(session, tmp_path):
    make_set(tmp_path)
    r = sync_challenges(session, tmp_path)
    assert (r.created, r.errors) == (3, [])  # 1 jeu + 2 challenges
    s = session.get(ChallengeSet, "jeu")
    assert s.quiz_duration == 240 and s.path == "jeu"
    a = session.get(Challenge, "jeu-a")
    assert a.title == {"fr": "A"} and a.validation_type is ValidationType.flag and a.path == "jeu/a"

    r = sync_challenges(session, tmp_path)
    assert (r.created, r.updated, r.unchanged) == (0, 0, 3)

    write(tmp_path / "jeu" / "a" / "README.fr.md", "énoncé modifié")  # le README compte dans le hachage
    r = sync_challenges(session, tmp_path)
    assert r.updated == 1

    shutil.rmtree(tmp_path / "jeu" / "b")
    r = sync_challenges(session, tmp_path)
    assert r.deactivated == 1
    assert session.get(Challenge, "jeu-b").active is False  # désactivé, pas supprimé

    make_set(tmp_path)  # b revient
    r = sync_challenges(session, tmp_path)
    assert session.get(Challenge, "jeu-b").active is True


def test_sync_reports_bad_files_and_duplicates(session, tmp_path):
    make_set(tmp_path)
    write(tmp_path / "jeu" / "c" / "challenge.yml", "id: x\n")  # pas de title ni validation
    write(tmp_path / "jeu" / "d" / "challenge.yml", yaml.dump({
        "id": "jeu-a", "title": {"fr": "doublon"}, "validation": {"type": "none"}}))
    write(tmp_path / "autre" / "set.yml", "pas: un id\n")
    r = sync_challenges(session, tmp_path)
    assert len(r.errors) == 3
    assert session.get(Challenge, "jeu-a").title == {"fr": "A"}  # le doublon n'a rien écrasé
    assert session.scalars(select(ChallengeSet)).all()[0].id == "jeu"


def test_missing_dir(session, tmp_path):
    assert sync_challenges(session, tmp_path / "absent").errors


def test_read_readme_fallback_and_confinement(tmp_path):
    make_set(tmp_path)
    assert read_readme(tmp_path, "jeu/a", "en") == "énoncé a"  # repli sur le français
    import pytest
    with pytest.raises(ValueError):
        read_readme(tmp_path, "../..", "fr")


def test_sync_real_challs(session, challs_dir):
    r = sync_challenges(session, challs_dir)
    assert r.errors == []
    assert r.created == 22 + 210   # challs/boxes : 4 jeux VM VMware, 102 challenges (flags alternatifs compris)
    assert sync_challenges(session, challs_dir).unchanged == 22 + 210
