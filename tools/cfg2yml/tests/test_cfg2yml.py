"""Tests de cfg2yml : python -m pytest tools/cfg2yml/tests"""
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cfg2yml as c  # noqa: E402

PROVIDER = {
    "ctf-web": {"id": "ctf-web", "image": "ctf-web", "port": "80", "traefikport": "80"},
    "ctf-ssh": {"id": "ctf-ssh", "image": "ctf-ssh", "port": "22", "traefikport": ""},
}


def convert(tmp_path, cfg: str, files=(), name="set"):
    d = tmp_path / name
    d.mkdir()
    (d / "challenges.cfg").write_text(cfg, encoding="utf-8")
    for f in files:
        (d / f).write_text("x")
    report = c.Report()
    gen = c.convert_set(d, Path(name), PROVIDER, report)
    return gen, report


def load(gen, rel):
    return yaml.safe_load(gen.files[Path(rel)])


def test_parser_keeps_indentation_and_comments():
    r = c.Report()
    secs = c.parse_cfg(
        "# commentaire\n[A]\nname: x\ndescription:\n    # Titre\n    ligne\n\n      indentée\nvalue: 3\n", r, "t")
    assert secs[0].fields["name"] == "x"
    assert secs[0].fields["description"] == "# Titre\nligne\n\n  indentée"
    assert secs[0].fields["value"] == "3"


def test_parser_strips_wrapping_quotes():
    secs = c.parse_cfg('[A]\ndescription: "\n    texte\n    "\n', c.Report(), "t")
    assert secs[0].fields["description"] == "texte"


def test_markdown_conversion_skips_code():
    out = c.convert_markdown("__gras__\n.\n~ item\n```\n__init__ ~ x\n```\n`__a__` et __b__")
    assert out == "**gras**\n\n- item\n```\n__init__ ~ x\n```\n`__a__` et **b**"


def test_flag_qcm_text_and_hints(tmp_path):
    cfg = """[Intro]
category: Cat
theme: T
description:
    intro
[F]
name: Flag
value: 5
category: Cat
flag: ESNA_x
hint: un indice
hint2: un autre
description:
    énoncé
[Q]
name: Qcm
value: 1
type: QCM
maxtry: 2
description:
    question
QCM:
    + bonne
    - mauvaise
[T]
name: Cours
type: Text
description:
    du texte
"""
    gen, rep = convert(tmp_path, cfg)
    f = load(gen, "f/challenge.yml")
    assert f["validation"] == {"type": "flag", "flag": "ESNA_x"}
    assert f["points"] == 5 and f["hints"] == [{"fr": "un indice"}, {"fr": "un autre"}]
    q = load(gen, "q/challenge.yml")
    assert q["validation"]["choices"] == [{"text": "bonne", "correct": True}, {"text": "mauvaise", "correct": False}]
    assert q["validation"]["max_attempts"] == 2
    assert load(gen, "t/challenge.yml")["validation"] == {"type": "none"}
    assert gen.stats["flag"] == 1 and gen.stats["qcm"] == 1 and gen.stats["none"] == 1
    assert gen.files[Path("f/README.fr.md")] == "énoncé\n"


def test_multiple_flags_become_a_list(tmp_path):
    cfg = "[Intro]\n[F]\nname: Multi\nvalue: 5\nflag: Elliot\nflag2: elliot\nflag3: ELLIOT\ndescription:\n    x\n"
    gen, rep = convert(tmp_path, cfg)
    assert load(gen, "f/challenge.yml")["validation"] == {"type": "flag", "flag": ["Elliot", "elliot", "ELLIOT"]}
    assert any("réponses alternatives" in m for _, _, m in rep.items)


def test_single_flag_stays_a_string(tmp_path):
    cfg = "[Intro]\n[F]\nname: Un\nvalue: 5\nflag: ESNA_x\ndescription:\n    x\n"
    gen, rep = convert(tmp_path, cfg)
    assert load(gen, "f/challenge.yml")["validation"] == {"type": "flag", "flag": "ESNA_x"}


def test_duplicate_flag_values_are_deduped(tmp_path):
    cfg = "[Intro]\n[F]\nname: Dup\nvalue: 5\nflag: x\nflag2: x\ndescription:\n    x\n"
    gen, rep = convert(tmp_path, cfg)
    assert load(gen, "f/challenge.yml")["validation"] == {"type": "flag", "flag": "x"}


def test_dynamic_flag(tmp_path):
    cfg = "[Intro]\n[C]\nname: d\nflag_type: dynamic\nflag_location: /x\nflag: PRE_XXXX\n"
    gen, rep = convert(tmp_path, cfg)
    v = load(gen, "c/challenge.yml")["validation"]
    assert v == {"type": "flag", "dynamic": True, "prefix": "PRE_", "legacy_flag_location": "/x"}
    assert any("FLAG" in m for _, _, m in rep.items)


def test_box_from_intro_and_variables(tmp_path):
    cfg = """[Intro]
docker: ctf-web
timer: 240
[C]
name: web
flag: f
description:
    Va sur WEBSERVER_URL/CHALL_DOCKERNAME/ ou ssh CHALL_DOCKERNAME
"""
    gen, _ = convert(tmp_path, cfg)
    s = load(gen, "set.yml")
    assert s["quiz"] == {"duration": 240}
    assert s["boxes"]["ctf-web"]["services"]["main"] == {"image": "ctf-web", "http": {"port": 80, "route": "path"}}
    assert load(gen, "c/challenge.yml")["box"] == "ctf-web"
    assert gen.files[Path("c/README.fr.md")] == "Va sur {{ box.main.url }} ou ssh {{ box.main.host }}\n"


def test_tcp_box_and_per_challenge_docker(tmp_path):
    cfg = "[Intro]\n[C]\nname: n\ndocker: ctf-ssh\n"
    gen, _ = convert(tmp_path, cfg)
    svc = load(gen, "set.yml")["boxes"]["ctf-ssh"]["services"]["main"]
    assert svc["tcp"] == [{"port": 22, "publish": False}] and "http" not in svc


def test_unknown_image_and_missing_file_warn(tmp_path):
    cfg = "[Intro]\ndocker: inconnue\n[C]\nname: n\nfile: absent.zip\n"
    _, rep = convert(tmp_path, cfg)
    msgs = " ".join(m for _, _, m in rep.warnings)
    assert "absente de challenge-box-provider.cfg" in msgs and "absent.zip" in msgs


def test_ids_unique_and_reserved_dirs(tmp_path):
    cfg = "[Intro]\n[Build]\nname: a\n[build]\nname: b\n[C]\nname: c\n"
    gen, rep = convert(tmp_path, cfg)
    dirs = sorted({p.parts[0] for p in gen.files if len(p.parts) > 1})
    assert "build" not in dirs and len(dirs) == 3
    ids = [load(gen, f"{d}/challenge.yml")["id"] for d in dirs]
    assert len(set(ids)) == 3


def test_latex_braces_warn(tmp_path):
    cfg = "[Intro]\n[C]\nname: n\ndescription:\n    \frac{{a}}{b}\n"
    _, rep = convert(tmp_path, cfg)
    assert any("LaTeX" in m for _, _, m in rep.warnings)


def test_dry_run_writes_nothing_and_no_overwrite(tmp_path, capsys):
    d = tmp_path / "jeux" / "a"
    d.mkdir(parents=True)
    (d / "challenges.cfg").write_text("[Intro]\n[C]\nname: n\nflag: f\n", encoding="utf-8")
    assert c.main([str(tmp_path / "jeux"), "-q"]) == 0
    assert not (d / "set.yml").exists()
    assert c.main([str(tmp_path / "jeux"), "--write", "-q"]) == 0
    assert (d / "set.yml").is_file() and (d / "challenges.cfg").is_file()
    (d / "set.yml").write_text("edité")
    c.main([str(tmp_path / "jeux"), "--write", "-q"])
    assert (d / "set.yml").read_text() == "edité"
    c.main([str(tmp_path / "jeux"), "--write", "--force", "-q"])
    assert (d / "set.yml").read_text() != "edité"


def test_real_challs_convert_cleanly():
    root = c.REPO_ROOT / "challs"
    if not root.is_dir():
        pytest.skip("pas de challs/")
    report = c.Report()
    provider = c.load_provider_cfg(c.DEFAULT_PROVIDER_CFG)
    total = 0
    for d in c.find_sets(root):
        gen = c.convert_set(d, d.relative_to(root), provider, report)
        assert gen is not None
        total += gen.stats["sections"]
        for rel, content in gen.files.items():
            if rel.suffix == ".yml":
                yaml.safe_load(content)
    assert total > 0
