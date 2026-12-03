"""Cadre des pages connectées : colonne d'index (gauche) et panneau de notifications (droite) (docs/specs.md §8).

- Index : profil, terminal, sujets regroupés par thème, scores, à propos. Mêmes règles de visibilité que l'accueil
  (event actif : seulement ses challenges).
- Notifications : instances en cours avec leur fin de vie (le compte à rebours est fait dans le navigateur, le serveur
  signale l'expiration par SSE) et messages diffusés par les enseignants (table ``broadcasts``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, selectinload

from . import events, play
from . import instances as inst_svc
from .models import (Broadcast, Event, EventClass, EventUser, Instance, InstanceKind, Membership, Role, SchoolClass, User,
                     utcnow)

MAX_TEXT = 500
DURATIONS_HOURS = (1, 4, 24, 72)   # choix proposés à l'enseignant
VISIBLE_MAX = 10                   # messages affichés au plus


class BroadcastError(Exception):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message, self.status = message, status


# --------------------------------------------------------------------------- catalogue (accueil et index)

def catalog(db: Session, user: User, event: Event | None) -> list[dict]:
    """Thèmes -> sujets visibles, avec l'avancement de l'utilisateur."""
    lang = user.locale if user.locale in play.LANGS else "fr"
    challenges = play.visible_challenges(db, event)
    solved = play.done_ids(db, user.id, event, challenges)
    sets = []
    for _set_id, group in groupby(challenges, key=lambda c: c.set_id):
        items = list(group)
        s = items[0].set
        sets.append({
            "id": s.id, "theme": s.theme or "", "label": play.tr(s.label, lang) if s.label else s.id,
            "timed": bool(s.quiz_duration), "total": len(items), "done": sum(1 for c in items if c.id in solved),
            "points": sum(c.points for c in items),
        })
    sets.sort(key=lambda s: (s["theme"].lower(), s["label"].lower()))
    return [{"name": t, "sets": list(g)} for t, g in groupby(sets, key=lambda s: s["theme"])]


# --------------------------------------------------------------------------- messages des enseignants

def _targets_user(user_id: int):
    """Condition SQL : message destiné à cet utilisateur."""
    return or_(
        Broadcast.class_id.is_(None) & Broadcast.event_id.is_(None),
        Broadcast.class_id.in_(select(Membership.class_id).where(Membership.user_id == user_id)),
        Broadcast.event_id.in_(select(EventUser.event_id).where(EventUser.user_id == user_id)),
        Broadcast.event_id.in_(select(EventClass.event_id).join(Membership, Membership.class_id == EventClass.class_id)
                               .where(Membership.user_id == user_id)),
    )


def visible_broadcasts(db: Session, user: User, now: datetime | None = None) -> list[Broadcast]:
    now = now or utcnow()
    q = (select(Broadcast).options(selectinload(Broadcast.author)).where(Broadcast.expires_at > now)
         .order_by(Broadcast.created_at.desc(), Broadcast.id.desc()).limit(VISIBLE_MAX))
    if user.role != Role.teacher:  # un enseignant voit tous les messages en cours
        q = q.where(_targets_user(user.id))
    return list(db.scalars(q))


def active_broadcasts(db: Session, now: datetime | None = None) -> list[Broadcast]:
    """Pour la page de gestion : tous les messages encore affichés."""
    now = now or utcnow()
    return list(db.scalars(select(Broadcast).options(selectinload(Broadcast.author))
                           .where(Broadcast.expires_at > now).order_by(Broadcast.created_at.desc())))


@dataclass
class BroadcastData:
    text: str
    hours: int
    class_id: int | None = None
    event_id: int | None = None


def create_broadcast(db: Session, data: BroadcastData, author: User) -> Broadcast:
    text = "\n".join(line.rstrip() for line in (data.text or "").strip().splitlines())
    if not text:
        raise BroadcastError("Le message est vide.")
    if len(text) > MAX_TEXT:
        raise BroadcastError(f"Message trop long ({MAX_TEXT} caractères au plus).")
    if data.hours not in DURATIONS_HOURS:
        raise BroadcastError("Durée d'affichage invalide.")
    if data.class_id is not None and data.event_id is not None:
        raise BroadcastError("Choisir une classe ou un event, pas les deux.")
    if data.class_id is not None and db.get(SchoolClass, data.class_id) is None:
        raise BroadcastError("Classe introuvable.", 404)
    if data.event_id is not None and db.get(Event, data.event_id) is None:
        raise BroadcastError("Event introuvable.", 404)
    now = utcnow()
    b = Broadcast(text=text, author_id=author.id, class_id=data.class_id, event_id=data.event_id,
                  created_at=now, expires_at=now + timedelta(hours=data.hours))
    db.add(b)
    db.flush()
    return b


def end_broadcast(db: Session, broadcast_id: int) -> bool:
    """Retire un message (il n'est plus affiché nulle part)."""
    b = db.get(Broadcast, broadcast_id)
    if b is None:
        return False
    b.expires_at = utcnow()
    return True


def purge_broadcasts(db: Session, older_than_days: int = 30) -> int:
    res = db.execute(delete(Broadcast).where(Broadcast.expires_at < utcnow() - timedelta(days=older_than_days)))
    return res.rowcount or 0


# --------------------------------------------------------------------------- notifications d'un utilisateur

def notices(db: Session, user: User) -> dict:
    rows = inst_svc.active_instances(db, user.id)
    return {"instances": rows, "broadcasts": visible_broadcasts(db, user)}


def xterm_of(rows: list[Instance]) -> Instance | None:
    return next((i for i in rows if i.kind == InstanceKind.xterm), None)


def frame(db: Session, user: User, event: Event | None = None) -> dict:
    """Tout ce qu'il faut à base.html pour l'index et le panneau de notifications."""
    if event is None:
        event = events.active_event(db, user)
    data = notices(db, user)
    return {"themes": catalog(db, user, event), "xterm": xterm_of(data["instances"]), "exam": events.is_exam(event),
            **data}
