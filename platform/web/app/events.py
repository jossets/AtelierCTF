"""Events : inscription, event actif d'un étudiant, périmètre des challenges, résultats (docs/specs.md §4).

Règles :

- Un étudiant est inscrit à un event directement (``event_users``) ou par une de ses classes (``event_classes``).
- L'**event actif** d'un étudiant est celui dont la fenêtre ``[starts_at, ends_at)`` contient l'instant présent. Si
  plusieurs se chevauchent, l'examen passe avant l'atelier, puis la fin la plus proche.
- Pendant un event, les points et les soumissions lui sont rattachés (``event_id``) ; hors event, ``event_id`` est NULL.
- Si l'event a une liste de challenges, l'étudiant ne voit que celle-ci (y compris les challenges ``visibility: event``).
  Sans liste, l'event ne change pas ce qui est visible : il sert seulement à regrouper les points.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from .auth import as_utc
from .models import (
    Challenge,
    Event,
    EventChallenge,
    EventClass,
    EventMode,
    EventUser,
    Membership,
    NetworkPolicy,
    SchoolClass,
    Solve,
    Submission,
    User,
    utcnow,
)


class EventError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def is_exam(event: Event | None) -> bool:
    return event is not None and event.mode == EventMode.examen


# --------------------------------------------------------------------------- inscription et event actif

def _enrolled(user_id: int):
    """Condition SQL : l'étudiant est inscrit à l'event (directement ou par une classe)."""
    return or_(
        Event.id.in_(select(EventUser.event_id).where(EventUser.user_id == user_id)),
        Event.id.in_(select(EventClass.event_id).join(Membership, Membership.class_id == EventClass.class_id)
                     .where(Membership.user_id == user_id)),
    )


def is_enrolled(db: Session, user_id: int, event_id: int) -> bool:
    return db.scalar(select(Event.id).where(Event.id == event_id, _enrolled(user_id))) is not None


def active_event(db: Session, user: User, now: datetime | None = None) -> Event | None:
    now = now or utcnow()
    return db.scalars(
        select(Event).where(Event.starts_at <= now, Event.ends_at > now, _enrolled(user.id))
        .order_by((Event.mode == EventMode.examen).desc(), Event.ends_at, Event.id).limit(1)
    ).first()


def upcoming_events(db: Session, user: User, now: datetime | None = None, limit: int = 5) -> list[Event]:
    now = now or utcnow()
    return list(db.scalars(select(Event).where(Event.starts_at > now, _enrolled(user.id))
                           .order_by(Event.starts_at).limit(limit)))


def challenge_ids(db: Session, event: Event) -> set[str]:
    return set(db.scalars(select(EventChallenge.challenge_id).where(EventChallenge.event_id == event.id)))


def network_policy_override(event: Event | None) -> str | None:
    return event.network_policy.value if event is not None and event.network_policy is not None else None


# --------------------------------------------------------------------------- gestion (enseignant)

@dataclass
class EventData:
    name: str
    mode: EventMode
    starts_at: datetime
    ends_at: datetime
    network_policy: NetworkPolicy | None = None
    class_ids: list[int] | None = None
    user_emails: list[str] | None = None
    challenge_ids: list[str] | None = None


def _check_dates(starts_at: datetime, ends_at: datetime) -> None:
    if as_utc(ends_at) <= as_utc(starts_at):
        raise EventError("La fin doit suivre le début.", 422)


def _set_members(db: Session, event: Event, data: EventData) -> None:
    if data.class_ids is not None:
        ids = sorted(set(data.class_ids))
        found = set(db.scalars(select(SchoolClass.id).where(SchoolClass.id.in_(ids))))
        if found != set(ids):
            raise EventError(f"Classe inconnue : {sorted(set(ids) - found)}", 422)
        db.execute(delete(EventClass).where(EventClass.event_id == event.id))
        db.add_all(EventClass(event_id=event.id, class_id=i) for i in ids)
    if data.user_emails is not None:
        emails = sorted({e.strip().lower() for e in data.user_emails if e.strip()})
        users = {u.email: u.id for u in db.scalars(select(User).where(User.email.in_(emails)))}
        missing = [e for e in emails if e not in users]
        if missing:
            raise EventError(f"Comptes inconnus : {missing}", 422)
        db.execute(delete(EventUser).where(EventUser.event_id == event.id))
        db.add_all(EventUser(event_id=event.id, user_id=users[e]) for e in emails)
    if data.challenge_ids is not None:
        ids = sorted(set(data.challenge_ids))
        found = set(db.scalars(select(Challenge.id).where(Challenge.id.in_(ids))))
        if found != set(ids):
            raise EventError(f"Challenges inconnus : {sorted(set(ids) - found)}", 422)
        db.execute(delete(EventChallenge).where(EventChallenge.event_id == event.id))
        db.add_all(EventChallenge(event_id=event.id, challenge_id=i) for i in ids)


def save_event(db: Session, data: EventData, event: Event | None = None, created_by: int | None = None) -> Event:
    _check_dates(data.starts_at, data.ends_at)
    if event is None:
        event = Event(created_by=created_by, name="", starts_at=data.starts_at, ends_at=data.ends_at)
        db.add(event)
    event.name = data.name.strip()
    event.mode = data.mode
    event.network_policy = data.network_policy
    event.starts_at, event.ends_at = data.starts_at, data.ends_at
    db.flush()
    _set_members(db, event, data)
    db.commit()
    return event


def delete_event(db: Session, event: Event) -> None:
    """Un event qui a reçu des réponses ne se supprime pas : ses points et ses soumissions feraient défaut."""
    if db.scalar(select(func.count()).select_from(Submission).where(Submission.event_id == event.id)):
        raise EventError("Cet event a déjà reçu des réponses : il ne peut plus être supprimé.", 409)
    db.delete(event)
    db.commit()


def event_summary(db: Session, event: Event, now: datetime | None = None) -> dict:
    now = as_utc(now or utcnow())
    state = "upcoming" if now < as_utc(event.starts_at) else ("running" if now < as_utc(event.ends_at) else "ended")
    return {
        "id": event.id, "name": event.name, "mode": event.mode.value,
        "network_policy": event.network_policy.value if event.network_policy else None,
        "starts_at": event.starts_at, "ends_at": event.ends_at, "state": state,
        "class_ids": sorted(db.scalars(select(EventClass.class_id).where(EventClass.event_id == event.id))),
        "user_emails": sorted(db.scalars(select(User.email).join(EventUser, EventUser.user_id == User.id)
                                         .where(EventUser.event_id == event.id))),
        "challenge_ids": sorted(challenge_ids(db, event)),
    }


# --------------------------------------------------------------------------- participants et résultats

def participants(db: Session, event: Event) -> list[User]:
    """Étudiants inscrits (directement ou par classe), enseignants exclus."""
    direct = select(EventUser.user_id).where(EventUser.event_id == event.id)
    by_class = (select(Membership.user_id).join(EventClass, EventClass.class_id == Membership.class_id)
                .where(EventClass.event_id == event.id))
    return list(db.scalars(
        select(User).where(or_(User.id.in_(direct), User.id.in_(by_class)), User.anonymized_at.is_(None))
        .order_by(User.name, User.id)))


def results(db: Session, event: Event) -> dict:
    """Résultats complets pour l'enseignant, y compris les scores masqués aux étudiants en mode examen."""
    people = participants(db, event)
    ids = [u.id for u in people]
    solves: dict[int, dict[str, int]] = {u: {} for u in ids}
    for s in db.scalars(select(Solve).where(Solve.event_id == event.id)):
        solves.setdefault(s.user_id, {})[s.challenge_id] = s.points
    attempts: dict[int, int] = dict(db.execute(
        select(Submission.user_id, func.count()).where(Submission.event_id == event.id)
        .group_by(Submission.user_id)).all())
    last = dict(db.execute(select(Submission.user_id, func.max(Submission.created_at))
                           .where(Submission.event_id == event.id).group_by(Submission.user_id)).all())
    classes: dict[int, list[str]] = {}
    for uid, name in db.execute(select(Membership.user_id, SchoolClass.name)
                                .join(SchoolClass, SchoolClass.id == Membership.class_id)
                                .where(Membership.user_id.in_(ids or [0]))):
        classes.setdefault(uid, []).append(name)
    chall_ids = sorted(challenge_ids(db, event) | {c for d in solves.values() for c in d})
    rows = [{
        "user_id": u.id, "name": u.name, "email": u.email, "classes": sorted(classes.get(u.id, [])),
        "score": sum(solves[u.id].values()), "solved": len(solves[u.id]), "solved_ids": sorted(solves[u.id]),
        "attempts": attempts.get(u.id, 0), "last_activity": last.get(u.id),
    } for u in people]
    rows.sort(key=lambda r: (-r["score"], r["name"].lower(), r["user_id"]))
    return {"event": event_summary(db, event), "challenges": chall_ids, "rows": rows}


# --------------------------------------------------------------------------- classement d'un event

def event_scoreboard(db: Session, event: Event, limit: int = 100) -> list[dict]:
    stmt = (select(User.id, User.name, func.sum(Solve.points).label("score"), func.count(Solve.id).label("n"))
            .join(Solve, Solve.user_id == User.id)
            .where(Solve.event_id == event.id, User.is_active.is_(True), User.anonymized_at.is_(None))
            .group_by(User.id, User.name)
            .order_by(func.sum(Solve.points).desc(), func.max(Solve.solved_at), User.id))
    return [{"user_id": r.id, "name": r.name, "score": int(r.score), "solved": r.n, "rank": i}
            for i, r in enumerate(db.execute(stmt.limit(limit)).all(), start=1)]


def scoreboard_events(db: Session, user: User, now: datetime | None = None) -> list[Event]:
    """Events dont le classement est consultable : enseignant, tous ; étudiant, ses events en mode atelier."""
    from .models import Role
    stmt = select(Event).where(and_(Event.starts_at <= (now or utcnow())))
    if user.role != Role.teacher:
        stmt = stmt.where(Event.mode == EventMode.atelier, _enrolled(user.id))
    return list(db.scalars(stmt.order_by(Event.starts_at.desc()).limit(50)))
