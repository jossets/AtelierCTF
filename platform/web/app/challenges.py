"""Index des challenges : les fichiers de challs/ font foi, la base n'en garde qu'un reflet (docs/specs.md §5.1).

``sync_challenges`` lit chaque ``set.yml`` et chaque ``<challenge>/challenge.yml`` puis met la base à jour :
création, mise à jour si le contenu a changé (hachage des YAML et des README), désactivation de ce qui a disparu.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Challenge, ChallengeSet, ValidationType, Visibility, utcnow


@dataclass
class SyncResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deactivated: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{self.created} créé(s), {self.updated} mis à jour, {self.unchanged} inchangé(s), "
                f"{self.deactivated} désactivé(s), {len(self.errors)} erreur(s)")


def _hash_files(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode())
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _load_yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("le fichier doit contenir un dictionnaire YAML")
    return data


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def sync_challenges(session: Session, challs_dir: Path) -> SyncResult:
    root = challs_dir.resolve()
    result = SyncResult()
    if not root.is_dir():
        result.errors.append(f"dossier introuvable : {root}")
        return result

    seen_sets: set[str] = set()
    seen_challenges: set[str] = set()
    existing_sets = {s.id: s for s in session.scalars(select(ChallengeSet))}
    existing_ch = {c.id: c for c in session.scalars(select(Challenge))}
    owner_of: dict[str, str] = {}  # id de challenge -> chemin, pour repérer les doublons

    for set_yml in sorted(root.rglob("set.yml")):
        set_dir = set_yml.parent
        where = _rel(set_yml, root)
        try:
            spec = _load_yaml(set_yml)
            set_id = str(spec["id"])
        except Exception as exc:  # noqa: BLE001 - on rapporte et on continue
            result.errors.append(f"{where} : {exc!r}")
            continue
        if set_id in seen_sets:
            result.errors.append(f"{where} : id de jeu « {set_id} » déjà utilisé")
            continue
        seen_sets.add(set_id)

        set_files = [set_yml, *set_dir.glob("README.*.md")]
        values = dict(
            path=_rel(set_dir, root),
            theme=spec.get("theme"),
            category=spec.get("category"),
            label=spec.get("label"),
            quiz_duration=(spec.get("quiz") or {}).get("duration"),
            spec=spec,
            content_hash=_hash_files(set_files),
            active=True,
        )
        row = existing_sets.get(set_id)
        if row is None:
            row = ChallengeSet(id=set_id, **values)
            session.add(row)
            existing_sets[set_id] = row
            result.created += 1
        elif row.content_hash != values["content_hash"] or not row.active or row.path != values["path"]:
            for k, v in values.items():
                setattr(row, k, v)
            row.synced_at = utcnow()
            result.updated += 1
        else:
            result.unchanged += 1
        session.flush()

        for ch_yml in sorted(set_dir.glob("*/challenge.yml")):
            ch_dir = ch_yml.parent
            cwhere = _rel(ch_yml, root)
            try:
                cspec = _load_yaml(ch_yml)
                cid = str(cspec["id"])
                vtype = ValidationType(cspec["validation"]["type"])
                title = cspec["title"]
                if not isinstance(title, dict) or not title:
                    raise ValueError("title doit être un dictionnaire {langue: texte}")
                points = int(cspec.get("points", 0))
                visibility = Visibility(cspec.get("visibility", "public"))
            except Exception as exc:  # noqa: BLE001
                result.errors.append(f"{cwhere} : {exc!r}")
                continue
            if cid in owner_of:
                result.errors.append(f"{cwhere} : id « {cid} » déjà utilisé par {owner_of[cid]}")
                continue
            owner_of[cid] = cwhere
            seen_challenges.add(cid)

            cvalues = dict(
                set_id=set_id,
                path=_rel(ch_dir, root),
                title=title,
                category=str(cspec.get("category") or ""),
                points=points,
                visibility=visibility,
                position=int(cspec.get("order", 0)),
                validation_type=vtype,
                spec=cspec,
                content_hash=_hash_files([ch_yml, *ch_dir.glob("README.*.md")]),
                active=True,
            )
            crow = existing_ch.get(cid)
            if crow is None:
                crow = Challenge(id=cid, **cvalues)
                session.add(crow)
                existing_ch[cid] = crow
                result.created += 1
            elif crow.content_hash != cvalues["content_hash"] or not crow.active or crow.set_id != set_id \
                    or crow.path != cvalues["path"]:
                for k, v in cvalues.items():
                    setattr(crow, k, v)
                crow.synced_at = utcnow()
                result.updated += 1
            else:
                result.unchanged += 1

    # Ce qui n'est plus dans les fichiers est désactivé, jamais supprimé : les soumissions y restent liées.
    for sid, row in existing_sets.items():
        if sid not in seen_sets and row.active:
            row.active = False
            result.deactivated += 1
    for cid, crow in existing_ch.items():
        if cid not in seen_challenges and crow.active:
            crow.active = False
            result.deactivated += 1
    session.commit()
    return result


def read_readme(challs_dir: Path, rel_dir: str, lang: str = "fr") -> str:
    """Énoncé d'un challenge ou d'un jeu, avec repli sur le français. Refuse de sortir de challs_dir."""
    root = challs_dir.resolve()
    base = (root / rel_dir).resolve()
    if root not in base.parents and base != root:
        raise ValueError("chemin hors du dépôt de challenges")
    for code in (lang, "fr"):
        p = base / f"README.{code}.md"
        if p.is_file():
            return p.read_text(encoding="utf-8")
    return ""
