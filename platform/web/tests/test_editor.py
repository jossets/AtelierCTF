"""Éditeur web des challenges : écriture, validation, diff, patch applicable avec git, annulation."""
import shutil
import subprocess

import pytest
from sqlalchemy import select

from app import editor
from app.challenges import sync_challenges
from app.models import Challenge, Role
from tests.test_auth import add_user, csrf, db, login, make_client  # noqa: F401
from tests.test_quiz import qchalls  # noqa: F401

Q3 = "qz/q3/challenge.yml"


def _lf(root):
    """Les fixtures écrivent en CRLF sous Windows : on repart de fichiers LF, comme dans le dépôt."""
    for f in root.rglob("*"):
        if f.is_file():
            f.write_bytes(f.read_bytes().replace(bytes([13, 10]), bytes([10])))
    return root


@pytest.fixture
def dirs(qchalls, tmp_path):  # noqa: F811
    return _lf(qchalls), tmp_path / "edits"


@pytest.fixture
def t(make_client, qchalls, tmp_path):  # noqa: F811
    _lf(qchalls)
    client = make_client(challs_dir=qchalls, edits_dir=tmp_path / "edits", quiz_sweep_interval=0)
    with db(client) as s:
        sync_challenges(s, qchalls)
    client.sid = add_user(client)
    add_user(client, email="prof@exemple.org", role=Role.teacher, name="Prof")
    login(client, email="prof@exemple.org")
    client.challs, client.edits = qchalls, tmp_path / "edits"
    return client


def post(client, url, /, **data):
    return client.post(url, data={**data, "csrf_token": csrf(client)})


def open_save(client, rel, text, base=None):
    cur, dg = editor.read_text(client.challs, rel)
    return post(client, "/teacher/challs/save", path=rel, content=text, base=base or dg)


# --------------------------------------------------------------------------- chemins

@pytest.mark.parametrize("rel", [
    "", "../x/set.yml", "qz/../set.yml", "/etc/passwd", "qz/annexe.txt", "qz/Dockerfile",
    "qz/set.yml/", "a/b/c/d/challenge.yml", "qz\\set.yml", "qz/q1/README.md", "qz/README.fra.md", "set.yml",
])
def test_paths_outside_the_allowlist_are_refused(rel):
    with pytest.raises(editor.EditError):
        editor.clean_path(rel)


def test_allowed_paths(dirs):
    challs, _ = dirs
    for rel in ("qz/set.yml", "qz/README.fr.md", "qz/q1/challenge.yml", "qz/q1/README.en.md", "qz/README.en.md"):
        assert editor.clean_path(rel) == rel
        assert editor.clean_path(rel, challs) == rel


def test_paths_must_belong_to_an_indexed_set(dirs):
    challs, _ = dirs
    (challs / "orphan").mkdir()
    (challs / "orphan" / "README.fr.md").write_text("x", encoding="utf-8")
    for rel in ("qz/q1/set.yml",                 # on ne crée pas de set.yml
                "qz/nouveau/challenge.yml",      # ni de challenge.yml
                "orphan/README.fr.md", "orphan/challenge.yml", "a/b/c/challenge.yml"):
        with pytest.raises(editor.EditError):
            editor.clean_path(rel, challs)
    assert editor.clean_path("qz/nouveau/README.fr.md", challs) == "qz/nouveau/README.fr.md"   # README d'un nouveau dossier de jeu : ok


def test_sets_nested_in_a_theme_folder_are_editable(dirs):
    challs, edits = dirs
    nested = challs / "theme" / "jeu"
    (nested / "c1").mkdir(parents=True)
    (nested / "set.yml").write_text("id: jeu\nlabel: Jeu\n", encoding="utf-8")
    (nested / "c1" / "challenge.yml").write_text(
        "id: jeu-1\ntitle: {fr: Un}\nvalidation: {type: flag, flag: F}\n", encoding="utf-8")
    for rel in ("theme/jeu/set.yml", "theme/jeu/README.fr.md", "theme/jeu/c1/challenge.yml", "theme/jeu/c1/README.fr.md"):
        assert editor.clean_path(rel, challs) == rel
    t, dg = editor.read_text(challs, "theme/jeu/c1/challenge.yml")
    editor.save(challs, edits, "theme/jeu/c1/challenge.yml", t.replace("title: {fr: Un}", "title: {fr: Deux}"), dg)
    assert [c.path for c in editor.changes(challs, edits, "theme/jeu")] == ["theme/jeu/c1/challenge.yml"]
    assert "theme/jeu/c1/challenge.yml" in editor.diff(challs, edits, "theme/jeu/c1")


# --------------------------------------------------------------------------- écriture

def test_save_keeps_the_original_and_reports_a_change(dirs):
    challs, edits = dirs
    text, dg = editor.read_text(challs, Q3)
    assert editor.changes(challs, edits) == []
    assert editor.save(challs, edits, Q3, text.replace("points: 5", "points: 7"), dg) is True
    assert "points: 7" in (challs / Q3).read_text(encoding="utf-8")
    assert [(c.path, c.state) for c in editor.changes(challs, edits)] == [(Q3, "modifié")]
    assert (edits / "baseline" / Q3).read_text(encoding="utf-8") == text


def test_identical_content_changes_nothing(dirs):
    challs, edits = dirs
    text, dg = editor.read_text(challs, Q3)
    assert editor.save(challs, edits, Q3, text, dg) is False
    assert not editor.has_changes(edits)


def test_editing_back_to_the_original_clears_the_flag(dirs):
    challs, edits = dirs
    text, dg = editor.read_text(challs, Q3)
    editor.save(challs, edits, Q3, text.replace("points: 5", "points: 6"), dg)
    _, dg2 = editor.read_text(challs, Q3)
    editor.save(challs, edits, Q3, text, dg2)
    assert editor.changes(challs, edits) == []


def test_stale_edit_is_refused(dirs):
    challs, edits = dirs
    text, dg = editor.read_text(challs, Q3)
    editor.save(challs, edits, Q3, text.replace("points: 5", "points: 6"), dg)
    with pytest.raises(editor.EditError) as e:
        editor.save(challs, edits, Q3, text.replace("points: 5", "points: 9"), dg)   # empreinte périmée
    assert e.value.status == 409
    assert "points: 6" in (challs / Q3).read_text(encoding="utf-8")


def test_validation_blocks_broken_files_and_id_change(dirs):
    challs, edits = dirs
    text, dg = editor.read_text(challs, Q3)
    for bad in ("id: [", "- liste", text.replace("id: qz-3", "id: autre"), text.replace("type: flag", "type: inconnu"),
                text.replace("title: {fr: Flag}", "title: Flag"), text.replace("points: 5", "points: beaucoup")):
        with pytest.raises(editor.EditError):
            editor.save(challs, edits, Q3, bad, dg)
    assert (challs / Q3).read_text(encoding="utf-8") == text and not editor.has_changes(edits)


def test_size_limit_and_nul(dirs):
    challs, edits = dirs
    _, dg = editor.read_text(challs, "qz/README.fr.md")
    with pytest.raises(editor.EditError):
        editor.save(challs, edits, "qz/README.fr.md", "x" * (editor.MAX_BYTES + 1), dg)
    with pytest.raises(editor.EditError):
        editor.save(challs, edits, "qz/README.fr.md", "a\0b", dg)


def test_new_file_then_revert_removes_it(dirs):
    challs, edits = dirs
    assert editor.read_text(challs, "qz/README.en.md") == ("", "absent")
    editor.save(challs, edits, "qz/README.en.md", "Hello", "absent")
    assert (challs / "qz" / "README.en.md").read_text(encoding="utf-8") == "Hello\n"
    assert [(c.path, c.state) for c in editor.changes(challs, edits)] == [("qz/README.en.md", "créé")]
    assert editor.revert(challs, edits) == 1
    assert not (challs / "qz" / "README.en.md").exists() and not editor.has_changes(edits)


def test_revert_restores_originals_by_scope(dirs):
    challs, edits = dirs
    originals = {}
    for rel in (Q3, "qz/q2/challenge.yml"):
        text, dg = editor.read_text(challs, rel)
        originals[rel] = text
        editor.save(challs, edits, rel, text.replace("points: ", "points: 1"), dg)
    assert len(editor.changes(challs, edits)) == 2
    assert len(editor.changes(challs, edits, "qz/q3")) == 1
    assert editor.revert(challs, edits, "qz/q3") == 1
    assert (challs / Q3).read_text(encoding="utf-8") == originals[Q3]
    assert [c.path for c in editor.changes(challs, edits)] == ["qz/q2/challenge.yml"]
    editor.revert(challs, edits)
    assert (challs / "qz/q2/challenge.yml").read_text(encoding="utf-8") == originals["qz/q2/challenge.yml"]


def test_crlf_files_stay_crlf(dirs):
    challs, edits = dirs
    p = challs / "qz" / "README.fr.md"
    p.write_bytes(b"ligne 1\r\nligne 2\r\n")
    _, dg = editor.read_text(challs, "qz/README.fr.md")
    editor.save(challs, edits, "qz/README.fr.md", "ligne 1\nligne 2 modifiée\n", dg)
    assert p.read_bytes() == "ligne 1\r\nligne 2 modifiée\r\n".encode("utf-8")


def test_scope_validation():
    for bad in ("..", "a/b/c/d", "a/../b", "a\\b"):
        with pytest.raises(editor.EditError):
            editor.clean_scope(bad)
    assert editor.clean_scope("/qz/q1/") == "qz/q1"


# --------------------------------------------------------------------------- patch

@pytest.mark.skipif(shutil.which("git") is None, reason="git absent")
def test_patch_applies_with_git_apply(dirs, tmp_path):
    challs, edits = dirs
    # Dépôt témoin : l'état d'origine, commité, avec challs/ à la racine.
    repo = tmp_path / "repo"
    shutil.copytree(challs, repo / "challs")

    def git(*a):
        return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, check=True,
                              capture_output=True, text=True)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")
    # Modifications : texte modifié, fichier créé sans saut de ligne final, fichier réécrit.
    t3, d3 = editor.read_text(challs, Q3)
    editor.save(challs, edits, Q3, t3.replace("SECRET_QUIZ", "AUTRE_FLAG").replace("points: 5", "points: 8"), d3)
    editor.save(challs, edits, "qz/README.en.md", "English\n\nstatement", "absent")
    editor.save(challs, edits, "qz/README.fr.md", "Nouvelle présentation\nsur deux lignes.\n",
                editor.read_text(challs, "qz/README.fr.md")[1])
    patch = editor.diff(challs, edits)
    assert "diff --git a/challs/qz/q3/challenge.yml" in patch and "new file mode" in patch
    (tmp_path / "x.patch").write_bytes(patch.encode("utf-8"))
    git("apply", "--check", str(tmp_path / "x.patch"))
    git("apply", str(tmp_path / "x.patch"))
    for rel in (Q3, "qz/README.en.md", "qz/README.fr.md"):
        assert (repo / "challs" / rel).read_bytes() == (challs / rel).read_bytes(), rel
    # patch limité à un challenge
    only = editor.diff(challs, edits, "qz/q3")
    assert "q3/challenge.yml" in only and "README" not in only


# --------------------------------------------------------------------------- routes

def test_pages_are_for_teachers_only(t):
    login(t)  # étudiant
    for path in ("/teacher/challs", f"/teacher/challs/edit?path={Q3}", "/teacher/challs/diff", "/teacher/challs/patch"):
        assert t.get(path).status_code == 403, path
    assert post(t, "/teacher/challs/save", path=Q3, content="x", base="y").status_code == 403
    assert post(t, "/teacher/challs/revert").status_code == 403


def test_save_through_the_ui_updates_the_index_and_shows_the_diff(t):
    page = t.get("/teacher/challs")
    assert page.status_code == 200 and "Quiz réseau" in page.text and "qz-3" in page.text
    edit = t.get(f"/teacher/challs/edit?path={Q3}")
    assert edit.status_code == 200 and "SECRET_QUIZ" in edit.text
    text, _ = editor.read_text(t.challs, Q3)
    r = open_save(t, Q3, text.replace("points: 5", "points: 9").replace("{fr: Flag}", "{fr: Drapeau}"))
    assert r.status_code == 303 and "ok=saved" in r.headers["location"]
    with db(t) as s:
        c = s.scalar(select(Challenge).where(Challenge.id == "qz-3"))
        assert c.points == 9 and c.title["fr"] == "Drapeau"        # l'index suit tout de suite
    assert "modifié" in t.get("/teacher/challs").text
    d = t.get("/teacher/challs/diff")
    assert "+points: 9" in d.text and "-points: 5" in d.text
    p = t.get("/teacher/challs/patch?scope=qz/q3")
    assert p.status_code == 200 and "attachment" in p.headers["content-disposition"]
    assert p.text.startswith("diff --git a/challs/qz/q3/challenge.yml")
    r = post(t, "/teacher/challs/revert", scope="qz/q3")
    assert r.status_code == 303
    with db(t) as s:
        assert s.scalar(select(Challenge).where(Challenge.id == "qz-3")).points == 5
    assert "Aucune modification" in t.get("/teacher/challs/diff").text


def test_invalid_save_shows_the_error_and_keeps_the_text(t):
    _, dg = editor.read_text(t.challs, Q3)
    r = post(t, "/teacher/challs/save", path=Q3, content="id: autre\ntitle: x", base=dg)
    assert r.status_code == 400 and "id: autre" in r.text and "ne peut pas changer" in r.text
    assert "SECRET_QUIZ" in (t.challs / Q3).read_text(encoding="utf-8")


def test_conflict_keeps_the_typed_text(t):
    text, dg = editor.read_text(t.challs, Q3)
    open_save(t, Q3, text.replace("points: 5", "points: 6"))
    r = post(t, "/teacher/challs/save", path=Q3, content=text.replace("points: 5", "points: 7"), base=dg)
    assert r.status_code == 409 and "points: 7" in r.text
    assert "points: 6" in (t.challs / Q3).read_text(encoding="utf-8")


def test_traversal_and_foreign_files_are_refused_by_routes(t):
    for rel in ("../outside/set.yml", "qz/annexe.txt", "/etc/passwd"):
        assert t.get("/teacher/challs/edit", params={"path": rel}).status_code in (400, 403, 404), rel
        assert post(t, "/teacher/challs/save", path=rel, content="x", base="absent").status_code in (400, 403), rel
    assert t.get("/teacher/challs/diff?scope=../..").status_code == 400
    assert post(t, "/teacher/challs/revert", scope="../..").status_code == 400
    assert (t.challs / "qz" / "annexe.txt").read_text(encoding="utf-8") == "annexe"


def test_markup_in_the_file_is_escaped_in_the_editor(t):
    _, dg = editor.read_text(t.challs, "qz/README.fr.md")
    post(t, "/teacher/challs/save", path="qz/README.fr.md", content="</textarea><script>alert(1)</script>", base=dg)
    page = t.get("/teacher/challs/edit?path=qz/README.fr.md").text
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page
    assert "<script>alert(1)" not in t.get("/teacher/challs/diff").text
