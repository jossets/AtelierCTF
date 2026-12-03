"""Côté étudiant : challenges visibles, énoncés, soumissions, points (docs/specs.md §4, §5).

Hors event, ``event_id`` est NULL. Pendant un event actif de l'étudiant (voir ``events.active_event``), points et
soumissions lui sont rattachés ; en mode examen, le résultat des QCM, le score et le classement restent masqués.
Reste à faire : questionnaires chronométrés (§5.5).
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from markdown_it import MarkdownIt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, contains_eager

from . import events
from .challenges import read_readme
from .security import dynamic_flag
from .models import (
    Challenge,
    ChallengeSet,
    Event,
    Membership,
    Solve,
    Submission,
    SubmissionKind,
    User,
    ValidationType,
    Visibility,
)

FLAG_MAX_LEN = 300
LANGS = ("fr", "en")

# html=False : un énoncé ne peut pas injecter de HTML ; les liens javascript: sont refusés par markdown-it (validateLink,
# aussi pour les URL détectées par linkify). Les énoncés viennent du dépôt git (enseignants), mais le site ne doit pas
# dépendre de cette confiance. linkify : les URL écrites en clair (http://…, www.…) deviennent des liens.
_md = (MarkdownIt("commonmark", {"html": False, "linkify": True, "breaks": False})
       .enable(["table", "linkify"]))
_md.linkify.set({"fuzzy_email": False})  # pas de mailto: inventé à partir d'un texte qui ressemble à une adresse


def tr(value, lang: str) -> str:
    """Texte traduit : ``{fr: ..., en: ...}`` avec repli sur le français, ou texte brut."""
    if isinstance(value, dict):
        return str(value.get(lang) or value.get("fr") or next(iter(value.values()), ""))
    return "" if value is None else str(value)


# --------------------------------------------------------------------------- visibilité

def visible_challenges(db: Session, event: Event | None = None) -> list[Challenge]:
    """Challenges actifs d'un jeu actif : les publics hors event ; dans un event qui a une liste, exactement cette liste
    (y compris les ``visibility: event``)."""
    stmt = (select(Challenge).join(ChallengeSet, Challenge.set_id == ChallengeSet.id)
            .options(contains_eager(Challenge.set))
            .where(Challenge.active.is_(True), ChallengeSet.active.is_(True))
            .order_by(ChallengeSet.theme, ChallengeSet.label, Challenge.position, Challenge.id))
    listed = events.challenge_ids(db, event) if event is not None else set()
    if listed:
        stmt = stmt.where(Challenge.id.in_(listed))
    else:
        stmt = stmt.where(Challenge.visibility == Visibility.public)
    return list(db.scalars(stmt))


def get_visible_challenge(db: Session, challenge_id: str, event: Event | None = None) -> Challenge | None:
    ch = db.get(Challenge, challenge_id)
    if ch is None or not ch.active or not ch.set.active:
        return None
    listed = events.challenge_ids(db, event) if event is not None else set()
    if listed:
        return ch if ch.id in listed else None
    return ch if ch.visibility == Visibility.public else None


def get_visible_set(db: Session, set_id: str) -> ChallengeSet | None:
    s = db.get(ChallengeSet, set_id)
    return s if s is not None and s.active else None


def submit_block_reason(ch: Challenge) -> str | None:
    """Pourquoi on ne peut pas encore répondre ici (None = réponse possible)."""
    if ch.set.quiz_duration:
        return "Ce challenge fait partie d'un questionnaire chronométré : répondez depuis la page du questionnaire."
    if ch.validation_type == ValidationType.none:
        return "Ce challenge est un contenu de cours : il n'y a rien à soumettre."
    return None


# --------------------------------------------------------------------------- énoncés

class _BoxView:
    """``{{ box.main.url }}``, ``{{ box.main.tcp.22 }}``… : valeurs de l'instance en marche, sinon une indication lisible."""

    def __init__(self, data=None) -> None:
        self._data = data

    def __getattr__(self, name: str) -> "_BoxView":
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def __getitem__(self, key) -> "_BoxView":
        value = self._data.get(str(key)) if isinstance(self._data, dict) else None
        return _BoxView(value)

    def __str__(self) -> str:
        if isinstance(self._data, str) and self._data:
            return self._data
        return "⟨lancez l'instance⟩"


_jinja = SandboxedEnvironment(autoescape=False, undefined=StrictUndefined)


def render_statement(source: str, *, platform_url: str, user: User, box: dict | None = None) -> str:
    """Variables du sujet puis Markdown, en HTML sûr. Un énoncé mal formé s'affiche tel quel plutôt que de planter."""
    try:
        text = _jinja.from_string(source).render(
            box=_BoxView(box), platform={"url": platform_url, "host": platform_url.split("//")[-1]},
            user={"login": user.email})
    except Exception:  # noqa: BLE001 - LaTeX, accolades isolées, variable inconnue…
        text = source
    return _md.render(text)


def statement_html(challs_dir: Path, rel_dir: str, lang: str, *, platform_url: str, user: User,
                   box: dict | None = None) -> str:
    return render_statement(read_readme(challs_dir, rel_dir, lang), platform_url=platform_url, user=user, box=box)


def attached_files(ch: Challenge) -> list[str]:
    files = ch.spec.get("files") or []
    return [str(f) for f in files] if isinstance(files, list) else []


def resolve_attachment(challs_dir: Path, ch: Challenge, name: str) -> Path | None:
    """Fichier joint déclaré par le challenge, confiné au dossier du jeu. None si non déclaré, absent ou hors du jeu."""
    if name not in attached_files(ch):
        return None
    set_dir = (challs_dir / ch.set.path).resolve()
    path = (set_dir / name).resolve()
    if set_dir not in path.parents or not path.is_file():
        return None
    return path


# --------------------------------------------------------------------------- QCM

def qcm_choices(ch: Challenge, lang: str) -> list[str]:
    return [tr(c.get("text"), lang) for c in (ch.spec.get("validation") or {}).get("choices", [])]


def qcm_correct(ch: Challenge) -> set[int]:
    return {i for i, c in enumerate((ch.spec.get("validation") or {}).get("choices", [])) if c.get("correct")}


def qcm_multiple(ch: Challenge) -> bool:
    spec = ch.spec.get("validation") or {}
    return bool(spec.get("multiple", len(qcm_correct(ch)) > 1))


# --------------------------------------------------------------------------- soumission

@dataclass
class Outcome:
    status: str          # correct | wrong | already_solved | blocked | invalid | exhausted
    message: str = ""
    points: int = 0


def _in_event(column, event_id: int | None):
    return column.is_(None) if event_id is None else column == event_id


def is_solved(db: Session, user_id: int, challenge_id: str, event_id: int | None = None) -> bool:
    return db.scalar(select(Solve.id).where(Solve.user_id == user_id, Solve.challenge_id == challenge_id,
                                            _in_event(Solve.event_id, event_id))) is not None


def attempts_count(db: Session, user_id: int, challenge_id: str, event_id: int | None = None) -> int:
    return db.scalar(select(func.count()).select_from(Submission).where(
        Submission.user_id == user_id, Submission.challenge_id == challenge_id,
        _in_event(Submission.event_id, event_id))) or 0


def is_exam_qcm(ch: Challenge, event: Event | None) -> bool:
    """En examen, un QCM ne dit pas s'il est juste : il se soumet à nouveau jusqu'à la fin, la dernière réponse compte."""
    return events.is_exam(event) and ch.validation_type == ValidationType.qcm


def last_picks(db: Session, user_id: int, challenge_id: str, event_id: int | None) -> set[int]:
    row = db.scalars(select(Submission).where(
        Submission.user_id == user_id, Submission.challenge_id == challenge_id, Submission.kind == SubmissionKind.qcm,
        _in_event(Submission.event_id, event_id)).order_by(Submission.id.desc()).limit(1)).first()
    return {int(i) for i in row.answer} if row is not None and isinstance(row.answer, list) else set()


def done_ids(db: Session, user_id: int, event: Event | None, challenges: list[Challenge]) -> set[str]:
    """Challenges terminés d'après l'étudiant. En examen, un QCM compte comme fait dès qu'une réponse est envoyée :
    l'afficher « résolu » ou non révélerait si elle est juste."""
    eid = event.id if event is not None else None
    solved = user_solved_ids(db, user_id, eid)
    if not events.is_exam(event):
        return solved
    qcm = {c.id for c in challenges if c.validation_type == ValidationType.qcm}
    return (solved - qcm) | (submitted_qcm_ids(db, user_id, eid) & qcm)


def submitted_qcm_ids(db: Session, user_id: int, event_id: int | None) -> set[str]:
    return set(db.scalars(select(Submission.challenge_id).where(
        Submission.user_id == user_id, Submission.kind == SubmissionKind.qcm,
        _in_event(Submission.event_id, event_id)).distinct()))


def max_attempts(ch: Challenge) -> int | None:
    value = (ch.spec.get("validation") or {}).get("max_attempts")
    return int(value) if value else None


def submit(db: Session, user: User, ch: Challenge, *, flag: str | None = None,
           choices: list[int] | None = None, secret: str = "", event: Event | None = None) -> Outcome:
    """Valide une réponse, la journalise (juste ou fausse) et marque les points une seule fois.

    En examen, un QCM est resoumis librement : chaque envoi est journalisé, le point suit la dernière réponse et le
    résultat n'est pas affiché (statut ``submitted``).
    """
    if (reason := submit_block_reason(ch)) is not None:
        return Outcome("blocked", reason)
    eid = event.id if event is not None else None
    exam_qcm = is_exam_qcm(ch, event)
    if not exam_qcm:
        if is_solved(db, user.id, ch.id, eid):
            return Outcome("already_solved", "Déjà résolu, bravo !")
        limit = max_attempts(ch)
        if limit is not None and attempts_count(db, user.id, ch.id, eid) >= limit:
            return Outcome("exhausted",
                           f"Nombre de tentatives atteint ({limit}). Demandez à un enseignant de le réinitialiser.")

    graded = grade(db, user, ch, flag=flag, choices=choices, secret=secret)
    if isinstance(graded, str):
        return Outcome("invalid", graded)
    correct, kind, stored = graded

    db.add(Submission(user_id=user.id, challenge_id=ch.id, event_id=eid, kind=kind, correct=correct, answer=stored))
    if exam_qcm:
        return _store_exam_qcm(db, user, ch, eid, correct, stored)
    if not correct:
        db.commit()
        return Outcome("wrong", "Ce n'est pas la bonne réponse." if kind == SubmissionKind.qcm
                       else "Flag incorrect.")
    db.add(Solve(user_id=user.id, challenge_id=ch.id, event_id=eid, points=ch.points))
    try:
        db.commit()
    except IntegrityError:  # double envoi simultané : les index uniques partiels garantissent un seul Solve
        db.rollback()
        return Outcome("already_solved", "Déjà résolu, bravo !")
    return Outcome("correct", "Bravo !", points=ch.points)


def _store_exam_qcm(db: Session, user: User, ch: Challenge, eid: int | None, correct: bool, picked) -> Outcome:
    """Examen : le point suit la dernière réponse (ajouté si juste, retiré si fausse). Rien n'est révélé."""
    solve = db.scalars(select(Solve).where(Solve.user_id == user.id, Solve.challenge_id == ch.id,
                                           _in_event(Solve.event_id, eid))).first()
    if correct and solve is None:
        db.add(Solve(user_id=user.id, challenge_id=ch.id, event_id=eid, points=ch.points))
    elif not correct and solve is not None:
        db.delete(solve)
    try:
        db.commit()
    except IntegrityError:  # envoi simultané : le point existe déjà, on garde seulement la soumission
        db.rollback()
        db.add(Submission(user_id=user.id, challenge_id=ch.id, event_id=eid, kind=SubmissionKind.qcm,
                          correct=correct, answer=picked))
        db.commit()
    return Outcome("submitted", "Réponse enregistrée. Vous pouvez la modifier jusqu'à la fin de l'examen.")


def _accepted_flags(spec: dict) -> list[str]:
    """``validation.flag`` : une chaîne, ou une liste de réponses alternatives (variantes de casse/format)."""
    raw = spec.get("flag", "")
    values = raw if isinstance(raw, list) else [raw]
    return [str(v).strip() for v in values if str(v).strip()]


def grade(db: Session, user: User, ch: Challenge, *, flag: str | None = None, choices: list[int] | None = None,
          secret: str = "") -> tuple[bool, SubmissionKind, object] | str:
    """Corrige une réponse sans rien enregistrer : (juste ?, type, valeur à journaliser), ou un message si elle est vide
    ou invalide. Sert aux réponses une par une et aux questionnaires chronométrés."""
    spec = ch.spec.get("validation") or {}
    if ch.validation_type == ValidationType.flag:
        answer = (flag or "").strip()
        if not answer or len(answer) > FLAG_MAX_LEN:
            return "Saisissez un flag."
        if spec.get("dynamic"):
            prefix = str(spec.get("prefix", ""))
            expected = dynamic_flag(secret, user.id, ch.id, prefix) if secret else ""
            correct = bool(expected) and hmac.compare_digest(answer.encode(), expected.encode())
        else:
            # pas de court-circuit : chaque réponse alternative est comparée en temps constant.
            matches = [hmac.compare_digest(answer.encode(), e.encode()) for e in _accepted_flags(spec)]
            correct = any(matches)
        stored: object = answer
        if not correct and spec.get("dynamic") and secret:
            owner = _flag_owner(db, secret, ch, answer)
            if owner is not None and owner != user.id:
                stored = {"flag": answer, "shared_from": owner}  # partage de flag : alerte enseignant (§7)
        return correct, SubmissionKind.flag, stored
    if ch.validation_type == ValidationType.qcm:
        n = len(spec.get("choices", []))
        picked = sorted({i for i in (choices or []) if 0 <= i < n})
        if not picked:
            return "Cochez au moins une réponse."
        return set(picked) == qcm_correct(ch), SubmissionKind.qcm, picked
    return "Rien à soumettre pour ce challenge."


def _flag_owner(db: Session, secret: str, ch: Challenge, answer: str) -> int | None:
    """À qui appartient ce flag dynamique ? Un HMAC par compte : quelques millisecondes pour 800 étudiants."""
    prefix = str((ch.spec.get("validation") or {}).get("prefix", ""))
    if not answer.startswith(prefix):
        return None
    for uid in db.scalars(select(User.id)):
        if hmac.compare_digest(dynamic_flag(secret, uid, ch.id, prefix).encode(), answer.encode()):
            return uid
    return None


# --------------------------------------------------------------------------- scores

def user_solved_ids(db: Session, user_id: int, event_id: int | None = None) -> set[str]:
    return set(db.scalars(select(Solve.challenge_id).where(Solve.user_id == user_id,
                                                           _in_event(Solve.event_id, event_id))))


def user_score(db: Session, user_id: int, event_id: int | None = None) -> int:
    return db.scalar(select(func.coalesce(func.sum(Solve.points), 0)).where(
        Solve.user_id == user_id, _in_event(Solve.event_id, event_id))) or 0


def scoreboard(db: Session, *, class_id: int | None = None, since: datetime | None = None,
               until: datetime | None = None, event_id: int | None = None, limit: int = 100) -> list[dict]:
    """Classement filtrable par classe, par event et par période (docs/specs.md §4). Sans event : points hors event."""
    stmt = (select(User.id, User.name, func.sum(Solve.points).label("score"), func.count(Solve.id).label("n"),
                   func.max(Solve.solved_at).label("last"))
            .join(Solve, Solve.user_id == User.id)
            .where(_in_event(Solve.event_id, event_id), User.is_active.is_(True), User.anonymized_at.is_(None)))
    if class_id is not None:
        stmt = stmt.where(User.id.in_(select(Membership.user_id).where(Membership.class_id == class_id)))
    if since is not None:
        stmt = stmt.where(Solve.solved_at >= since)
    if until is not None:
        stmt = stmt.where(Solve.solved_at < until)
    stmt = stmt.group_by(User.id, User.name).order_by(func.sum(Solve.points).desc(), func.max(Solve.solved_at), User.id)
    rows = db.execute(stmt.limit(limit)).all()
    return [{"user_id": r.id, "name": r.name, "score": int(r.score), "solved": r.n, "rank": i}
            for i, r in enumerate(rows, start=1)]
