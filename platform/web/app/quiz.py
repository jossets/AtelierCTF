"""Questionnaires chronométrés (docs/specs.md §5.5).

Le serveur fait foi :

- ``start`` enregistre l'heure de fin (``deadline_at``) : début + durée, sans dépasser la fin de l'event.
- ``save`` remplace les réponses tant que ``maintenant < deadline_at + grâce``. La grâce (quelques secondes) absorbe la
  latence de la dernière sauvegarde automatique.
- ``finalize`` corrige et fige : manuellement (« Valider »), ou automatiquement par ``sweep`` (thread du serveur, toutes
  les quelques secondes) et par toute consultation de la page après l'échéance. La validation n'a donc pas besoin que
  le navigateur soit ouvert.

Concurrence : ``save`` et ``finalize`` relisent la tentative **verrouillée** (``SELECT … FOR UPDATE`` sous PostgreSQL),
dans une transaction courte. Une sauvegarde et une validation simultanées (deux onglets, ou le balayage) sont donc
sérialisées : la validation voit la dernière sauvegarde acceptée, et toute sauvegarde ultérieure est refusée. Le
balayage utilise ``SKIP LOCKED`` : plusieurs processus web peuvent balayer sans s'attendre. La validation est idempotente
(état vérifié sous verrou) et les index uniques de ``solves`` empêchent un double point.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import events, play
from .auth import as_utc
from .models import (
    Challenge,
    ChallengeSet,
    Event,
    QuizAttempt,
    QuizState,
    Solve,
    Submission,
    User,
    ValidationType,
    utcnow,
)

MAX_FLAG = play.FLAG_MAX_LEN


class QuizError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def _in_event(column, event_id: int | None):
    return column.is_(None) if event_id is None else column == event_id


# --------------------------------------------------------------------------- lecture

def questions(db: Session, s: ChallengeSet, event: Event | None) -> list[Challenge]:
    return [c for c in play.visible_challenges(db, event) if c.set_id == s.id]


def current_attempt(db: Session, user_id: int, set_id: str, event_id: int | None) -> QuizAttempt | None:
    return db.scalars(select(QuizAttempt).where(
        QuizAttempt.user_id == user_id, QuizAttempt.set_id == set_id, _in_event(QuizAttempt.event_id, event_id),
        QuizAttempt.archived_at.is_(None))).first()


def remaining(attempt: QuizAttempt, now: datetime | None = None) -> float:
    return max(0.0, (as_utc(attempt.deadline_at) - as_utc(now or utcnow())).total_seconds())


def is_open(attempt: QuizAttempt, grace: float, now: datetime | None = None) -> bool:
    if attempt.state != QuizState.started or attempt.archived_at is not None:
        return False
    return as_utc(now or utcnow()) < as_utc(attempt.deadline_at) + timedelta(seconds=grace)


def is_overdue(attempt: QuizAttempt, grace: float, now: datetime | None = None) -> bool:
    return attempt.state == QuizState.started and attempt.archived_at is None and not is_open(attempt, grace, now)


def _locked(db: Session, attempt_id: int, skip_locked: bool = False) -> QuizAttempt | None:
    stmt = (select(QuizAttempt).where(QuizAttempt.id == attempt_id)
            .with_for_update(skip_locked=skip_locked)
            .execution_options(populate_existing=True))  # jamais l'objet en cache : la version verrouillée
    return db.scalars(stmt).first()


# --------------------------------------------------------------------------- démarrage

def start(db: Session, user: User, s: ChallengeSet, event: Event | None) -> QuizAttempt:
    if not s.quiz_duration:
        raise QuizError("Ce jeu n'est pas un questionnaire chronométré.")
    eid = event.id if event is not None else None
    existing = current_attempt(db, user.id, s.id, eid)
    if existing is not None:
        return existing  # une seule tentative : on ne redémarre jamais le chrono
    if not questions(db, s, event):
        raise QuizError("Aucune question disponible.", 404)
    now = utcnow()
    deadline = now + timedelta(seconds=int(s.quiz_duration))
    if event is not None:
        deadline = min(deadline, as_utc(event.ends_at))
        if deadline <= now + timedelta(seconds=5):
            raise QuizError("L'event se termine : il est trop tard pour démarrer ce questionnaire.", 409)
    attempt = QuizAttempt(user_id=user.id, set_id=s.id, event_id=eid, started_at=now, deadline_at=deadline,
                          state=QuizState.started, answers={})
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:  # double clic, deux onglets : l'index unique partiel garde une seule tentative
        db.rollback()
        existing = current_attempt(db, user.id, s.id, eid)
        if existing is None:
            raise QuizError("Démarrage simultané, réessayez.", 409) from None
        return existing
    return attempt


# --------------------------------------------------------------------------- réponses

def clean_answers(chs: list[Challenge], raw_choices: dict[str, list[str]], raw_flags: dict[str, str]) -> dict:
    """Réponses du formulaire → ``{challenge_id: [indices]}`` (QCM) ou ``{challenge_id: "flag"}``. Le reste est ignoré."""
    out: dict[str, object] = {}
    for ch in chs:
        if ch.validation_type == ValidationType.qcm:
            n = len((ch.spec.get("validation") or {}).get("choices", []))
            picked = sorted({int(v) for v in raw_choices.get(ch.id, []) if str(v).isdigit() and int(v) < n})
            if picked:
                out[ch.id] = picked
        elif ch.validation_type == ValidationType.flag:
            value = (raw_flags.get(ch.id) or "").strip()
            if value:
                out[ch.id] = value[:MAX_FLAG]
    return out


def save(db: Session, attempt_id: int, user: User, answers: dict, grace: float) -> QuizAttempt:
    attempt = _locked(db, attempt_id)
    if attempt is None or attempt.user_id != user.id or attempt.archived_at is not None:
        db.rollback()
        raise QuizError("Questionnaire introuvable.", 404)
    if not is_open(attempt, grace):
        db.rollback()
        raise QuizError("Le temps est écoulé : vos réponses précédentes ont été conservées.", 409)
    attempt.answers = dict(answers)  # nouvel objet : SQLAlchemy détecte le changement de la colonne JSON
    db.commit()
    return attempt


# --------------------------------------------------------------------------- validation

@dataclass
class Finalized:
    user_id: int
    event_id: int | None
    exam: bool


def finalize(db: Session, attempt_id: int, *, auto: bool, secret: str, skip_locked: bool = False,
             user: User | None = None) -> Finalized | None:
    """Corrige et fige la tentative. None si elle l'était déjà (ou verrouillée ailleurs, avec ``skip_locked``)."""
    attempt = _locked(db, attempt_id, skip_locked=skip_locked)
    if attempt is None or attempt.state != QuizState.started or attempt.archived_at is not None:
        db.rollback()
        return None
    if user is not None and attempt.user_id != user.id:
        db.rollback()
        raise QuizError("Questionnaire introuvable.", 404)
    return _finalize_locked(db, attempt, auto=auto, secret=secret)


def submit(db: Session, attempt_id: int, user: User, answers: dict, *, grace: float, secret: str) -> Finalized | None:
    """« Valider » : dernières réponses du formulaire **et** validation, dans la même transaction verrouillée. Une
    sauvegarde automatique plus ancienne ne peut donc pas s'intercaler. Après l'échéance (grâce comprise), les réponses
    envoyées sont ignorées : la dernière sauvegarde acceptée fait foi."""
    attempt = _locked(db, attempt_id)
    if attempt is None or attempt.user_id != user.id or attempt.archived_at is not None:
        db.rollback()
        raise QuizError("Questionnaire introuvable.", 404)
    if attempt.state != QuizState.started:
        db.rollback()
        return None
    late = not is_open(attempt, grace)
    if not late:
        attempt.answers = dict(answers)
    return _finalize_locked(db, attempt, auto=late, secret=secret)


def _finalize_locked(db: Session, attempt: QuizAttempt, *, auto: bool, secret: str) -> Finalized:
    owner = db.get(User, attempt.user_id)
    s = db.get(ChallengeSet, attempt.set_id)
    event = db.get(Event, attempt.event_id) if attempt.event_id is not None else None
    answers = attempt.answers or {}
    now = utcnow()
    for ch in questions(db, s, event):
        value = answers.get(ch.id)
        if value is None or ch.validation_type == ValidationType.none:
            continue
        graded = play.grade(db, owner, ch, flag=value if isinstance(value, str) else None,
                            choices=value if isinstance(value, list) else None, secret=secret)
        if isinstance(graded, str):
            continue
        correct, kind, stored = graded
        db.add(Submission(user_id=owner.id, challenge_id=ch.id, event_id=attempt.event_id, kind=kind,
                          correct=correct, answer=stored, created_at=now))
        if correct and not play.is_solved(db, owner.id, ch.id, attempt.event_id):
            db.add(Solve(user_id=owner.id, challenge_id=ch.id, event_id=attempt.event_id, points=ch.points,
                         solved_at=now))
    attempt.state = QuizState.auto_submitted if auto else QuizState.submitted
    attempt.submitted_at = now
    db.commit()
    return Finalized(owner.id, attempt.event_id, events.is_exam(event))


def sweep(db: Session, *, secret: str, grace: float) -> list[Finalized]:
    """Valide les questionnaires échus (même si plus personne n'a la page ouverte)."""
    limit = utcnow() - timedelta(seconds=grace)
    ids = list(db.scalars(select(QuizAttempt.id).where(
        QuizAttempt.state == QuizState.started, QuizAttempt.archived_at.is_(None), QuizAttempt.deadline_at <= limit)
        .order_by(QuizAttempt.deadline_at).limit(500)))
    db.rollback()
    done = []
    for attempt_id in ids:
        result = finalize(db, attempt_id, auto=True, secret=secret, skip_locked=True)
        if result is not None:
            done.append(result)
    return done


def finalize_if_overdue(db: Session, attempt: QuizAttempt | None, *, secret: str, grace: float) -> Finalized | None:
    """Consultation après l'échéance : on n'attend pas le balayage."""
    if attempt is not None and is_overdue(attempt, grace):
        result = finalize(db, attempt.id, auto=True, secret=secret)
        db.refresh(attempt)
        return result
    return None


# --------------------------------------------------------------------------- résultats

def review(db: Session, attempt: QuizAttempt, chs: list[Challenge], lang: str) -> list[dict]:
    """Pour l'étudiant, après validation en atelier : sa réponse et si elle est juste (jamais la bonne réponse)."""
    solved = play.user_solved_ids(db, attempt.user_id, attempt.event_id)
    answers = attempt.answers or {}
    rows = []
    for ch in chs:
        if ch.validation_type == ValidationType.none:
            continue
        value = answers.get(ch.id)
        if isinstance(value, list):
            choices = play.qcm_choices(ch, lang)
            shown = ", ".join(choices[i] for i in value if i < len(choices))
        else:
            shown = value or ""
        rows.append({"id": ch.id, "title": play.tr(ch.title, lang), "points": ch.points, "answer": shown,
                     "answered": value is not None, "correct": ch.id in solved})
    return rows


# --------------------------------------------------------------------------- réinitialisation (enseignant)

def reset(db: Session, teacher: User, set_id: str, user_ids: list[int], event_id: int | None) -> int:
    """Archive les tentatives (historique conservé) et retire les points du questionnaire : l'étudiant peut recommencer.

    Une tentative en cours est archivée aussi : son chrono s'arrête et ses réponses ne seront pas corrigées.
    """
    s = db.get(ChallengeSet, set_id)
    if s is None or not s.quiz_duration:
        raise QuizError("Questionnaire inconnu.", 404)
    now = utcnow()
    attempts = list(db.scalars(select(QuizAttempt).where(
        QuizAttempt.set_id == set_id, QuizAttempt.user_id.in_(user_ids or [0]),
        _in_event(QuizAttempt.event_id, event_id), QuizAttempt.archived_at.is_(None)).with_for_update()))
    for a in attempts:
        a.archived_at, a.archived_by = now, teacher.id
    challenge_ids = select(Challenge.id).where(Challenge.set_id == set_id)
    db.execute(delete(Solve).where(Solve.user_id.in_(user_ids or [0]), Solve.challenge_id.in_(challenge_ids),
                                   _in_event(Solve.event_id, event_id)))
    db.commit()
    return len(attempts)
