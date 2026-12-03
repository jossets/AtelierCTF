#!/usr/bin/env python3
"""cfg2yml : convertit les anciens ``challenges.cfg`` vers le format décrit dans docs/specs.md §5.

Pour chaque dossier contenant un ``challenges.cfg`` (un « jeu » de challenges) :

    <jeu>/set.yml                       thème, catégorie, boxes, quiz éventuel
    <jeu>/README.fr.md                  ex-description de [Intro]
    <jeu>/<challenge>/challenge.yml     métadonnées, validation (flag / qcm / none)
    <jeu>/<challenge>/README.fr.md      énoncé

Par défaut c'est un **essai à blanc** : rien n'est écrit, seul le rapport est affiché.
    --write       écrit à côté des challenges.cfg (n'efface ni ne modifie aucun fichier existant)
    --out DIR     écrit une copie de l'arborescence générée dans DIR (fichiers générés seulement)
    --force       autorise à remplacer les challenge.yml / set.yml / README.*.md déjà générés

Les fichiers joints (``file:``) ne sont ni copiés ni déplacés : ``files:`` les désigne par leur chemin
relatif au dossier du jeu.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROVIDER_CFG = REPO_ROOT / "tools" / "challenge-box-provider" / "challenge-box-provider.cfg"
# Noms de dossier à ne pas écraser dans un jeu (contenus d'images, fichiers de déploiement…)
RESERVED_DIRS = {"build", "files", "graylog", "atelier"}

KEY_RE = re.compile(r"^([A-Za-z_][\w.-]*)\s*[:=]\s?(.*)$")
SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*$")


# --------------------------------------------------------------------------- modèle

@dataclass
class RawSection:
    name: str
    fields: dict[str, str] = field(default_factory=dict)
    line: int = 0


@dataclass
class Report:
    """Messages de conversion, regroupés par jeu."""
    items: list[tuple[str, str, str]] = field(default_factory=list)  # (niveau, où, message)

    def warn(self, where: str, msg: str) -> None:
        self.items.append(("WARN", where, msg))

    def info(self, where: str, msg: str) -> None:
        self.items.append(("INFO", where, msg))

    @property
    def warnings(self) -> list[tuple[str, str, str]]:
        return [i for i in self.items if i[0] == "WARN"]


# --------------------------------------------------------------------------- lecture du .cfg

def read_text(path: Path, report: Report, where: str) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        report.warn(where, "fichier non UTF-8, relu en cp1252")
        return raw.decode("cp1252", errors="replace")


def parse_cfg(text: str, report: Report, where: str) -> list[RawSection]:
    """Lecteur INI qui conserve l'indentation des valeurs multi-lignes.

    - une ligne ``#`` en colonne 0 est un commentaire (une ligne ``#`` indentée est du contenu Markdown) ;
    - une ligne vide ou indentée prolonge la valeur en cours ;
    - ``clé: valeur`` en colonne 0 ouvre une nouvelle clé.
    """
    sections: list[RawSection] = []
    cur: RawSection | None = None
    key: str | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal key, buf
        if cur is not None and key is not None:
            value = _finish_value(buf)
            if key in cur.fields:
                report.warn(f"{where} [{cur.name}]", f"clé « {key} » en double, la dernière est conservée")
            cur.fields[key] = value
        key, buf = None, []

    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.rstrip("\r\n")
        if line.startswith("#") or line.startswith(";"):
            continue
        m = SECTION_RE.match(line)
        if m:
            flush()
            name = m.group(1).strip()
            if any(s.name.lower() == name.lower() for s in sections):
                report.warn(where, f"section « {name} » en double (ligne {lineno})")
            cur = RawSection(name, line=lineno)
            sections.append(cur)
            continue
        if cur is None:
            continue
        if line[:1] in (" ", "\t") or not line.strip():
            if key is not None:
                buf.append(line)
            continue
        m = KEY_RE.match(line)
        if m:
            flush()
            key = m.group(1).lower()
            buf = [m.group(2)]
        else:
            report.warn(f"{where} [{cur.name}]", f"ligne {lineno} non reconnue, ajoutée à la valeur précédente")
            if key is not None:
                buf.append(line)
    flush()
    return sections


def _finish_value(buf: list[str]) -> str:
    """Retire l'indentation commune, les lignes vides de tête/queue et d'éventuels guillemets englobants."""
    first, rest = buf[0], buf[1:]
    body = textwrap.dedent("\n".join(rest)) if rest else ""
    if first.strip():
        # valeur sur la même ligne que la clé
        value = first.strip() + ("\n" + body if body.strip() else "")
    else:
        value = body
    value = value.strip("\n")
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"' and stripped.count('"') == 2:
        value = stripped[1:-1].strip("\n")
    elif stripped == '"':
        value = ""
    elif stripped.startswith('"') and stripped.endswith('"') and stripped.count('"') == 2:
        value = stripped[1:-1]
    return value.rstrip()


# --------------------------------------------------------------------------- fichiers de référence

def load_provider_cfg(path: Path | None) -> dict[str, dict]:
    """Lit challenge-box-provider.cfg (une entrée JSON par ligne) : id -> {image, port, traefikport, duration}."""
    entries: dict[str, dict] = {}
    if path is None or not path.is_file():
        return entries
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        entries[obj.get("id", "")] = obj
        if obj.get("image"):
            entries.setdefault(obj["image"], obj)
    return entries


# --------------------------------------------------------------------------- conversion du texte

_FENCE_RE = re.compile(r"(^```.*?^```[ \t]*$)", re.M | re.S)
_INLINE_CODE_RE = re.compile(r"(`[^`\n]*`)")
_BOLD_RE = re.compile(r"__(\S(?:.*?\S)?)__")


def convert_markdown(text: str) -> str:
    """Balisage maison -> Markdown standard (hors blocs de code)."""
    text = text.replace("\x91", "’").replace("\x92", "’")
    parts = _FENCE_RE.split(text)
    out: list[str] = []
    for i, part in enumerate(parts):
        if i % 2 == 1:  # bloc de code : inchangé
            out.append(part)
            continue
        lines = []
        for line in part.split("\n"):
            if line.strip() == ".":
                line = ""
            else:
                line = re.sub(r"^(\s*)~ ", r"\1- ", line)
                line = line.replace("</br>", "<br>")
                line = "".join(
                    seg if j % 2 == 1 else _BOLD_RE.sub(r"**\1**", seg)
                    for j, seg in enumerate(_INLINE_CODE_RE.split(line))
                )
            lines.append(line)
        out.append("\n".join(lines))
    return "".join(out)


def convert_variables(text: str, box: str | None, report: Report, where: str) -> str:
    """IPSERVER, WEBSERVER_URL, CHALL_DOCKERNAME, {IP_SERVER} -> variables de la nouvelle plateforme."""
    if "{{" in text or "{%" in text:
        report.warn(where, "le texte contient « {{ » ou « {% » (LaTeX ?) : à échapper pour le moteur de variables")
    found = [v for v in ("WEBSERVER_URL", "CHALL_DOCKERNAME", "IPSERVER", "{IP_SERVER}") if v in text]
    if not found:
        return text
    if box:
        text = text.replace("http://{IP_SERVER}/IPSERVER/", "{{ box.main.url }}")  # motif de ctf-caldera
        text = text.replace("WEBSERVER_URL/CHALL_DOCKERNAME/", "{{ box.main.url }}")
        text = text.replace("CHALL_DOCKERNAME", "{{ box.main.host }}")
    else:
        if "CHALL_DOCKERNAME" in text:
            report.warn(where, "CHALL_DOCKERNAME sans box associée : variable laissée telle quelle")
    text = text.replace("{IP_SERVER}", "{{ platform.host }}").replace("IPSERVER", "{{ platform.host }}")
    text = text.replace("WEBSERVER_URL", "{{ platform.url }}")
    report.warn(where, "variables d'adresse remplacées (%s) : à vérifier" % ", ".join(found))
    return text


def parse_qcm(text: str) -> list[dict]:
    choices: list[dict] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s[0] in "+-" and (len(s) == 1 or s[1] in " \t"):
            choices.append({"text": s[1:].strip(), "correct": s[0] == "+"})
        elif choices:
            choices[-1]["text"] += "\n" + s
        else:
            choices.append({"text": s, "correct": False})
    return choices


# --------------------------------------------------------------------------- helpers

def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-") or "x"


_FLAG_KEY_RE = re.compile(r"^flag\d*$")   # flag, flag1, flag2... (pas flag_type ni flag_location)


def _flag_values(f: dict) -> list[str]:
    """Réponses acceptées pour un challenge : ``flag`` puis les variantes ``flag1``, ``flag2``… dans leur ordre
    d'apparition dans le fichier, dédupliquées, vides ignorées."""
    out: list[str] = []
    for k, v in f.items():
        if _FLAG_KEY_RE.match(k):
            v = v.strip()
            if v and v not in out:
                out.append(v)
    return out


def unique(slug: str, taken: set[str]) -> str:
    cand, n = slug, 2
    while cand in taken:
        cand = f"{slug}-{n}"
        n += 1
    taken.add(cand)
    return cand


def to_int(value: str | None, default: int, report: Report, where: str, what: str) -> int:
    if value is None or not value.strip():
        return default
    try:
        return int(value.strip())
    except ValueError:
        report.warn(where, f"{what} « {value} » n'est pas un entier, {default} utilisé")
        return default


class _Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper: yaml.SafeDumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_representer)


def dump_yaml(data: dict) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100, default_flow_style=False)


# --------------------------------------------------------------------------- conversion d'un jeu

@dataclass
class Generated:
    files: dict[Path, str] = field(default_factory=dict)  # chemin relatif au dossier du jeu -> contenu
    stats: dict[str, int] = field(default_factory=dict)


def build_box(name: str, image: str, provider: dict[str, dict], report: Report, where: str) -> dict:
    entry = provider.get(image)
    service: dict = {"image": image}
    if entry is None:
        report.warn(where, f"image « {image} » absente de challenge-box-provider.cfg : ports à renseigner à la main")
        return {"services": {"main": service}}
    port = (entry.get("port") or "").strip()
    http_port = (entry.get("traefikport") or "").strip()
    if http_port:
        service["http"] = {"port": int(http_port), "route": "path"}
    elif port:
        service["tcp"] = [{"port": int(port), "publish": False}]
    return {"services": {"main": service}}


def convert_set(set_dir: Path, rel: Path, provider: dict[str, dict], report: Report) -> Generated | None:
    cfg_path = set_dir / "challenges.cfg"
    where = str(rel).replace("\\", "/")
    sections = parse_cfg(read_text(cfg_path, report, where), report, where)
    if not sections:
        report.warn(where, "aucune section trouvée")
        return None

    gen = Generated()
    set_slug = slugify(str(rel).replace("\\", "/").replace("/", "-"))
    intro = next((s for s in sections if s.name.lower() == "intro"), None)
    challenges = [s for s in sections if s is not intro]
    f_intro = intro.fields if intro else {}

    # --- boxes : docker: dans [Intro] (pour tout le jeu) ou dans un challenge
    boxes: dict[str, dict] = {}
    set_box = None
    if f_intro.get("docker", "").strip():
        image = f_intro["docker"].strip()
        set_box = slugify(image)
        boxes[set_box] = build_box(set_box, image, provider, report, where)
    for s in challenges:
        image = s.fields.get("docker", "").strip()
        if image and slugify(image) not in boxes:
            boxes[slugify(image)] = build_box(slugify(image), image, provider, report, f"{where} [{s.name}]")
    if (set_dir / "docker-compose.yml").is_file() and not boxes:
        report.warn(where, "docker-compose.yml sans clé « docker » : box partagée probable, à déclarer à la main (shared: true)")

    set_yml: dict = {"id": set_slug}
    for k in ("theme", "category", "label"):
        if f_intro.get(k, "").strip():
            set_yml[k] = f_intro[k].strip()
    if f_intro.get("timer", "").strip():
        set_yml["quiz"] = {"duration": to_int(f_intro["timer"], 0, report, where, "timer")}
        report.info(where, f"questionnaire chronométré : {set_yml['quiz']['duration']} s (catégorie « {set_yml.get('category', '?')} »)")
    if set_box:
        set_yml["box"] = set_box
    if boxes:
        set_yml["boxes"] = boxes
    set_yml["legacy"] = {"cfg": f"{where}/challenges.cfg"}
    gen.files[Path("set.yml")] = dump_yaml(set_yml)

    if f_intro.get("description", "").strip():
        text = convert_markdown(f_intro["description"])
        text = convert_variables(text, set_box, report, f"{where} [Intro]")
        gen.files[Path("README.fr.md")] = text.rstrip() + "\n"
    else:
        report.warn(where, "pas de description dans [Intro]")

    # --- challenges
    taken_dirs = {p.name for p in set_dir.iterdir() if p.is_dir()} | RESERVED_DIRS
    taken_ids: set[str] = set()
    counts = {"flag": 0, "dynamic": 0, "qcm": 0, "none": 0}
    for order, s in enumerate(challenges, 1):
        w = f"{where} [{s.name}]"
        f = s.fields
        cslug = slugify(s.name)
        dirname = unique(cslug, taken_dirs)
        if dirname != cslug and cslug in RESERVED_DIRS:
            report.info(w, f"dossier « {cslug} » réservé, challenge placé dans « {dirname} »")
        cid = unique(f"{set_slug}-{cslug}", taken_ids)

        box_image = f.get("docker", "").strip()
        box = slugify(box_image) if box_image else set_box

        ch: dict = {
            "id": cid,
            "title": {"fr": (f.get("name") or s.name).strip()},
            "category": (f.get("category") or f_intro.get("category") or "").strip(),
            "points": to_int(f.get("value"), 0, report, w, "value"),
            "visibility": "public",
            "order": order * 10,
        }
        if not f.get("name", "").strip():
            report.warn(w, "pas de « name » : le nom de section sert de titre")

        # validation
        ctype = f.get("type", "").strip().lower()
        flags = _flag_values(f)   # flag, flag1, flag2... : réponses alternatives (variantes de casse/format)
        flag = flags[0] if flags else ""
        dynamic = f.get("flag_type", "").strip().lower() == "dynamic"
        validation: dict
        if ctype == "qcm" or "qcm" in f:
            choices = parse_qcm(f.get("qcm", ""))
            if not choices:
                report.warn(w, "type QCM sans choix")
            elif not any(c["correct"] for c in choices):
                report.warn(w, "QCM sans bonne réponse (aucune ligne « + »)")
            validation = {"type": "qcm", "choices": choices}
            if f.get("maxtry", "").strip():
                validation["max_attempts"] = to_int(f["maxtry"], 0, report, w, "maxtry") or None
            if flag:
                report.warn(w, "QCM avec un flag : flag ignoré")
            counts["qcm"] += 1
        elif flag and dynamic:
            prefix = flag.replace("XXXX", "")
            validation = {"type": "flag", "dynamic": True, "prefix": prefix}
            if f.get("flag_location", "").strip():
                validation["legacy_flag_location"] = f["flag_location"].strip()
            report.warn(w, "flag dynamique : l'image doit lire la variable d'environnement FLAG (plus de remplacement de XXXX)")
            counts["dynamic"] += 1
        elif flags:
            validation = {"type": "flag", "flag": flags[0] if len(flags) == 1 else flags}
            if len(flags) > 1:
                report.info(w, f"{len(flags)} réponses alternatives acceptées (flag/flag1/flag2…)")
            counts["flag"] += 1
        else:
            validation = {"type": "none"}
            counts["none"] += 1
            if ctype not in ("text", ""):
                report.warn(w, f"type « {ctype} » inconnu, traité comme du contenu sans validation")
            if ctype == "" and not f.get("description", "").strip():
                report.warn(w, "ni flag, ni QCM, ni description : section vide")
        if dynamic and not flag:
            report.warn(w, "flag_type: dynamic sans flag")
        ch["validation"] = validation

        hints = [f[k].strip() for k in ("hint", "hint1", "hint2", "hint3") if f.get(k, "").strip()]
        if hints:
            ch["hints"] = [{"fr": h} for h in hints]

        if f.get("file", "").strip():
            names = [n.strip() for n in f["file"].split(",") if n.strip()]
            for n in names:
                if not (set_dir / n).is_file():
                    report.warn(w, f"fichier joint « {n} » introuvable dans le dossier du jeu")
            ch["files"] = names

        if box:
            ch["box"] = box
            if box not in boxes:
                report.warn(w, f"box « {box} » non définie")
        ch["legacy"] = {"section": s.name}
        gen.files[Path(dirname) / "challenge.yml"] = dump_yaml(ch)

        desc = f.get("description", "")
        if desc.strip():
            text = convert_variables(convert_markdown(desc), box, report, w)
            gen.files[Path(dirname) / "README.fr.md"] = text.rstrip() + "\n"
        elif validation["type"] != "none" or ctype == "text":
            report.warn(w, "pas d'énoncé (description vide)")

    gen.stats = counts | {"sections": len(challenges)}
    return gen


# --------------------------------------------------------------------------- orchestration

def find_sets(root: Path) -> list[Path]:
    return sorted(p.parent for p in root.rglob("challenges.cfg"))


def write_generated(gen: Generated, dest_dir: Path, force: bool, report: Report, where: str) -> int:
    n = 0
    for rel, content in gen.files.items():
        target = dest_dir / rel
        if target.exists() and not force:
            report.warn(where, f"{rel.as_posix()} existe déjà, non écrasé (--force pour remplacer)")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path, help="dossier à parcourir (ex. challs/) ou dossier d'un seul jeu")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="écrit à côté des challenges.cfg")
    mode.add_argument("--out", type=Path, help="écrit l'arborescence générée dans ce dossier")
    ap.add_argument("--force", action="store_true", help="remplace les fichiers déjà générés")
    ap.add_argument("--provider-cfg", type=Path, default=DEFAULT_PROVIDER_CFG, help="challenge-box-provider.cfg (ports et images)")
    ap.add_argument("--report", type=Path, help="écrit le rapport complet (Markdown) dans ce fichier")
    ap.add_argument("-q", "--quiet", action="store_true", help="n'affiche que le résumé")
    args = ap.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    root = args.root.resolve()
    if not root.is_dir():
        print(f"Dossier introuvable : {root}", file=sys.stderr)
        return 2
    provider = load_provider_cfg(args.provider_cfg)
    if not provider:
        print(f"Attention : {args.provider_cfg} illisible, les ports des boxes ne seront pas renseignés.", file=sys.stderr)

    sets = find_sets(root)
    if not sets:
        print("Aucun challenges.cfg trouvé.", file=sys.stderr)
        return 1

    report = Report()
    totals = {"sets": 0, "sections": 0, "flag": 0, "dynamic": 0, "qcm": 0, "none": 0, "written": 0}
    for set_dir in sets:
        rel = set_dir.relative_to(root) if set_dir != root else Path(set_dir.name)
        gen = convert_set(set_dir, rel, provider, report)
        if gen is None:
            continue
        totals["sets"] += 1
        for k in ("sections", "flag", "dynamic", "qcm", "none"):
            totals[k] += gen.stats[k]
        if args.write:
            totals["written"] += write_generated(gen, set_dir, args.force, report, str(rel).replace("\\", "/"))
        elif args.out:
            totals["written"] += write_generated(gen, args.out / rel, args.force, report, str(rel).replace("\\", "/"))

    lines = [f"# Rapport cfg2yml\n"]
    by_where: dict[str, list[tuple[str, str]]] = {}
    for level, where, msg in report.items:
        by_where.setdefault(where.split(" [")[0], []).append((level, f"{where} : {msg}"))
    for where, msgs in by_where.items():
        lines.append(f"## {where}\n")
        lines += [f"- **{lvl}** {m}" for lvl, m in msgs]
        lines.append("")
    summary = (
        f"{totals['sets']} jeu(x), {totals['sections']} challenge(s) : "
        f"{totals['flag']} flag statique, {totals['dynamic']} flag dynamique, {totals['qcm']} QCM, {totals['none']} sans validation. "
        f"{len(report.warnings)} avertissement(s)."
    )
    if args.write or args.out:
        summary += f" {totals['written']} fichier(s) écrit(s)."
    else:
        summary += " Essai à blanc : rien n'a été écrit (--write ou --out pour écrire)."
    lines.append("## Résumé\n\n" + summary + "\n")
    full = "\n".join(lines)
    if args.report:
        args.report.write_text(full, encoding="utf-8", newline="\n")
    if not args.quiet:
        print(full)
    else:
        print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
