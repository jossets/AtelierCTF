"""Édition des challenges depuis l'interface (docs/specs.md §5.1).

Les fichiers de ``challs/`` restent la référence. L'éditeur écrit directement dedans, mais à la **première**
modification d'un fichier il en garde l'original dans ``edits_dir/baseline/``. Cette copie sert à :

- savoir ce qui est « modifié » (comparaison avec l'original, pas avec git : le serveur de production n'a pas de dépôt) ;
- afficher le diff et produire un patch au format ``git apply`` (chemins ``challs/...``, à appliquer à la racine du dépôt) ;
- annuler les modifications (restauration de l'original).

Seuls quelques fichiers texte sont éditables (``set.yml``, ``challenge.yml``, ``README.<langue>.md``) : jamais de
Dockerfile, de script ni de fichier joint. L'``id`` d'un jeu ou d'un challenge ne peut pas changer (les soumissions y
sont liées).
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import yaml

from .models import ValidationType, Visibility

MAX_BYTES = 200_000
README_RE = re.compile(r"^README\.[a-z]{2}\.md$")
NEW_MARK = ".new"          # à côté d'une copie : le fichier n'existait pas à l'origine

_lock = threading.Lock()   # un seul écrivain à la fois (plusieurs enseignants possibles)


class EditError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


@dataclass
class Change:
    path: str      # relatif à challs/, séparateur /
    state: str     # "modifié" | "créé"


# --------------------------------------------------------------------------- chemins

def clean_path(rel: str, challs: Path | None = None) -> str:
    """Chemin relatif sûr et éditable, ou EditError.

    Éditables : ``set.yml`` et ``README.<langue>.md`` d'un jeu (dossier qui contient un ``set.yml``), ``challenge.yml`` et
    ``README.<langue>.md`` d'un challenge (sous-dossier direct d'un jeu). Les jeux peuvent être rangés dans un dossier de
    thème (``ctf-demo/nginx/``) : la règle suit l'arborescence réelle, avec ``challs`` fourni. On ne crée jamais de
    ``set.yml`` ni de ``challenge.yml`` ; seuls les README peuvent être créés.
    """
    rel = (rel or "").strip()
    parts = rel.split("/")
    if not rel or "\\" in rel or "\x00" in rel or rel.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise EditError("Chemin invalide.")
    name = parts[-1]
    is_readme = bool(README_RE.match(name))
    if not (len(parts) in (2, 3, 4) and (is_readme or name in ("set.yml", "challenge.yml"))):
        raise EditError("Ce fichier n'est pas éditable ici (seuls set.yml, challenge.yml et README.<langue>.md le sont).", 403)
    if challs is not None:
        root = challs.resolve()
        parent = root.joinpath(*parts[:-1])
        in_set = (parent / "set.yml").is_file()                       # fichier d'un jeu
        in_challenge = (parent.parent / "set.yml").is_file() and len(parts) >= 3   # fichier d'un challenge
        ok = {"set.yml": in_set and (parent / name).is_file(),
              "challenge.yml": in_challenge and (parent / name).is_file()}.get(name, in_set or in_challenge)
        if not ok:
            raise EditError("Ce fichier n'est pas éditable ici (hors d'un jeu ou d'un challenge indexé).", 403)
    return rel


def clean_scope(scope: str) -> str:
    """« » (tout), ou le dossier d'un jeu ou d'un challenge (1 à 3 niveaux)."""
    scope = (scope or "").strip().strip("/")
    if not scope:
        return ""
    parts = scope.split("/")
    if len(parts) > 3 or any(p in ("", ".", "..") or "\\" in p or "\x00" in p for p in parts):
        raise EditError("Périmètre invalide.")
    return scope


def _file(challs: Path, rel: str) -> Path:
    root = challs.resolve()
    p = (root / rel).resolve()
    if root not in p.parents:
        raise EditError("Chemin hors du dépôt de challenges.", 403)
    return p


def _base(edits: Path, rel: str) -> Path:
    return edits / "baseline" / rel


# --------------------------------------------------------------------------- lecture

def digest(data: bytes | None) -> str:
    return hashlib.sha256(data or b"").hexdigest()[:16] if data is not None else "absent"


def read(challs: Path, rel: str) -> bytes | None:
    p = _file(challs, clean_path(rel, challs))
    return p.read_bytes() if p.is_file() else None


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise EditError("Le fichier n'est pas en UTF-8.") from None


def read_text(challs: Path, rel: str) -> tuple[str, str]:
    """(texte, empreinte) ; texte vide et empreinte « absent » pour un fichier qui n'existe pas encore."""
    data = read(challs, rel)
    return ("" if data is None else _decode(data)), digest(data)


# --------------------------------------------------------------------------- validation

def validate(rel: str, text: str, current: bytes | None) -> None:
    """Refuse ce que l'indexation (challenges.sync_challenges) refuserait, et tout changement d'identifiant."""
    name = rel.rsplit("/", 1)[-1]
    if name.endswith(".md"):
        return
    try:
        spec = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise EditError(f"YAML invalide : {exc}") from None
    if not isinstance(spec, dict):
        raise EditError("Le fichier doit contenir un dictionnaire YAML.")
    try:
        if "id" not in spec:
            raise EditError("Clé « id » manquante.")
        if current is not None:
            old = yaml.safe_load(current.decode("utf-8")) or {}
            if str(old.get("id")) != str(spec["id"]):
                raise EditError("L'« id » ne peut pas changer : les soumissions y sont liées.")
        if name == "challenge.yml":
            ValidationType(spec["validation"]["type"])
            title = spec["title"]
            if not isinstance(title, dict) or not title:
                raise EditError("title doit être un dictionnaire {langue: texte}.")
            int(spec.get("points", 0))
            int(spec.get("order", 0))
            Visibility(spec.get("visibility", "public"))
    except EditError:
        raise
    except Exception as exc:  # noqa: BLE001 - clé absente, valeur inconnue…
        raise EditError(f"challenge.yml invalide : {exc!r}") from None


# --------------------------------------------------------------------------- écriture

def save(challs: Path, edits: Path, rel: str, text: str, base_digest: str) -> bool:
    """Écrit le fichier. ``base_digest`` est l'empreinte vue à l'ouverture : si le fichier a changé depuis
    (autre enseignant), on refuse plutôt que d'écraser. Retourne False si le contenu est identique."""
    rel = clean_path(rel, challs)
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise EditError("Fichier trop gros.", 413)
    if "\0" in text:
        raise EditError("Caractère nul interdit.")
    path = _file(challs, rel)
    with _lock:
        current = path.read_bytes() if path.is_file() else None
        if digest(current) != base_digest:
            raise EditError("Le fichier a été modifié par quelqu'un d'autre depuis l'ouverture : rechargez-le.", 409)
        crlf = current is not None and b"\r\n" in current
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if text and not text.endswith("\n"):
            text += "\n"
        data = (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")
        validate(rel, text, current)
        if data == current:
            return False
        base = _base(edits, rel)
        if not base.exists() and not base.with_name(base.name + NEW_MARK).exists():
            base.parent.mkdir(parents=True, exist_ok=True)
            if current is None:
                base.with_name(base.name + NEW_MARK).write_bytes(b"")
            else:
                base.write_bytes(current)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        # Revenu à l'original : plus rien à signaler.
        if base.exists() and base.read_bytes() == data:
            base.unlink()
            _prune(edits)
        return True


def _prune(edits: Path) -> None:
    root = edits / "baseline"
    if root.is_dir():
        for d in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass


# --------------------------------------------------------------------------- état

def changes(challs: Path, edits: Path, scope: str = "") -> list[Change]:
    scope = clean_scope(scope)
    root = edits / "baseline"
    out: list[Change] = []
    if not root.is_dir():
        return out
    for f in sorted(root.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(root).as_posix()
        created = rel.endswith(NEW_MARK)
        if created:
            rel = rel[: -len(NEW_MARK)]
        if scope and not (rel == scope or rel.startswith(scope + "/")):
            continue
        try:
            clean_path(rel)
            now = _file(challs, rel).read_bytes() if _file(challs, rel).is_file() else None
        except EditError:
            continue
        if created:
            if now is not None:
                out.append(Change(rel, "créé"))
        elif now != f.read_bytes():
            out.append(Change(rel, "modifié"))
    return out


def modified_paths(challs: Path, edits: Path) -> set[str]:
    return {c.path for c in changes(challs, edits)}


def has_changes(edits: Path) -> bool:
    root = edits / "baseline"
    return root.is_dir() and any(p.is_file() for p in root.rglob("*"))


# --------------------------------------------------------------------------- diff et patch

def _lines(data: bytes | None) -> list[str]:
    if not data:
        return []
    return data.decode("utf-8", "replace").splitlines(keepends=True)


def _file_diff(rel: str, old: bytes | None, new: bytes | None) -> str:
    a, b = _lines(old), _lines(new)
    head = [f"diff --git a/challs/{rel} b/challs/{rel}\n"]
    if old is None:
        head.append("new file mode 100644\n")
    fa = "/dev/null" if old is None else f"a/challs/{rel}"
    fb = f"b/challs/{rel}"
    body: list[str] = []
    for line in difflib.unified_diff(a, b, fa, fb, n=3, lineterm="\n"):
        if line.endswith("\n"):
            body.append(line)
        else:                                   # dernière ligne sans saut de ligne (en-têtes comprises : jamais)
            body.append(line + "\n\\ No newline at end of file\n")
    return "".join(head + body) if body else ""


def diff(challs: Path, edits: Path, scope: str = "") -> str:
    """Patch unifié, applicable depuis la racine du dépôt avec ``git apply``."""
    parts = []
    for ch in changes(challs, edits, scope):
        base = _base(edits, ch.path)
        old = None if ch.state == "créé" else base.read_bytes()
        parts.append(_file_diff(ch.path, old, read(challs, ch.path)))
    return "".join(parts)


# --------------------------------------------------------------------------- annulation

def revert(challs: Path, edits: Path, scope: str = "") -> int:
    """Restaure les originaux du périmètre. Retourne le nombre de fichiers remis à l'état d'origine."""
    scope = clean_scope(scope)
    root = edits / "baseline"
    n = 0
    with _lock:
        if not root.is_dir():
            return 0
        for f in sorted(root.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(root).as_posix()
            created = rel.endswith(NEW_MARK)
            if created:
                rel = rel[: -len(NEW_MARK)]
            if scope and not (rel == scope or rel.startswith(scope + "/")):
                continue
            try:
                path = _file(challs, clean_path(rel))
            except EditError:
                continue
            if created:
                path.unlink(missing_ok=True)
            else:
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_bytes(f.read_bytes())
                os.replace(tmp, path)
            f.unlink()
            n += 1
        _prune(edits)
    return n
