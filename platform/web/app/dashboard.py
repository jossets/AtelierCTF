"""Tableau de bord enseignant (docs/specs.md §8), par event et/ou par classe.

- Event : soumissions et points de l'event, pour ses inscrits (restreints à une classe si elle est choisie).
- Classe seule : activité hors event des membres de la classe.

Les scores sont toujours en clair ici, y compris en examen : le masquage ne concerne que les étudiants.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from . import events
from .auth import as_utc
from .models import (
    Challenge,
    ChallengeSet,
    Event,
    Host,
    Instance,
    InstanceState,
    QuizAttempt,
    QuizState,
    Membership,
    Role,
    SchoolClass,
    Solve,
    Submission,
    SubmissionKind,
    User,
    utcnow,
)
from .play import tr

ACTIVE = (InstanceState.starting, InstanceState.running)
RECENT_FAILURES = 15
ALERTS = 20
ALERT_SCAN = 5000           # soumissions fausses examinées pour les alertes de partage
CHART_W, CHART_H, CHART_POINTS = 600, 120, 150


@dataclass
class Scope:
    event: Event | None
    cls: SchoolClass | None

    @property
    def empty(self) -> bool:
        return self.event is None and self.cls is None


def members(db: Session, scope: Scope) -> list[User]:
    if scope.event is not None:
        people = events.participants(db, scope.event)
        if scope.cls is not None:
            ids = set(db.scalars(select(Membership.user_id).where(Membership.class_id == scope.cls.id)))
            people = [u for u in people if u.id in ids]
        return [u for u in people if u.role == Role.student]
    if scope.cls is not None:
        return list(db.scalars(
            select(User).join(Membership, Membership.user_id == User.id)
            .where(Membership.class_id == scope.cls.id, User.role == Role.student, User.anonymized_at.is_(None))
            .order_by(User.name, User.id)))
    return []


def member_ids(db: Session, scope: Scope) -> set[int]:
    return {u.id for u in members(db, scope)}


def _event_cond(column, scope: Scope):
    return column == scope.event.id if scope.event is not None else column.is_(None)


def _short(answer) -> str:
    if isinstance(answer, dict):
        answer = answer.get("flag", "")
    if isinstance(answer, list):
        return "choix " + ", ".join(str(int(i) + 1) for i in answer)
    text = str(answer or "")
    return text if len(text) <= 60 else text[:57] + "…"


def _chart(points: list[tuple[datetime, int]], start: datetime, end: datetime) -> dict:
    """Polyline SVG du score cumulé (calculée ici : pas de bibliothèque de graphiques à charger)."""
    total = max([p for _, p in points] + [1])
    span = max((end - start).total_seconds(), 1.0)
    if len(points) > CHART_POINTS:  # échantillonnage régulier, dernier point conservé
        step = len(points) / CHART_POINTS
        points = [points[int(i * step)] for i in range(CHART_POINTS)] + [points[-1]]
    coords = [(0.0, float(CHART_H))]
    last_y = float(CHART_H)
    for t, p in points:
        x = min(max((as_utc(t) - start).total_seconds() / span, 0.0), 1.0) * CHART_W
        y = CHART_H - p / total * CHART_H
        coords += [(x, last_y), (x, y)]
        last_y = y
    coords.append((CHART_W * min((utcnow() - start).total_seconds() / span, 1.0), last_y))
    return {"w": CHART_W, "h": CHART_H, "max": total,
            "points": " ".join(f"{x:.1f},{y:.1f}" for x, y in coords),
            "start": start, "end": end}


def build(db: Session, scope: Scope) -> dict:
    people = members(db, scope)
    ids = [u.id for u in people] or [0]
    now = utcnow()

    cells: dict[tuple[int, str], dict] = {}
    for uid, cid, n, ok, last in db.execute(
            select(Submission.user_id, Submission.challenge_id, func.count(),
                   func.sum(case((Submission.correct.is_(True), 1), else_=0)), func.max(Submission.created_at))
            .where(_event_cond(Submission.event_id, scope), Submission.user_id.in_(ids))
            .group_by(Submission.user_id, Submission.challenge_id)):
        cells[(uid, cid)] = {"attempts": n, "solved_at": None, "last": last}
    solves = list(db.execute(
        select(Solve.user_id, Solve.challenge_id, Solve.points, Solve.solved_at)
        .where(_event_cond(Solve.event_id, scope), Solve.user_id.in_(ids)).order_by(Solve.solved_at)))
    score: dict[int, int] = {}
    for uid, cid, pts, at in solves:
        cells.setdefault((uid, cid), {"attempts": 0, "last": at})["solved_at"] = at
        score[uid] = score.get(uid, 0) + pts

    listed = events.challenge_ids(db, scope.event) if scope.event is not None else set()
    chall_ids = listed | {cid for _, cid in cells}
    challenges = list(db.execute(
        select(Challenge.id, Challenge.title, Challenge.points).join(ChallengeSet, ChallengeSet.id == Challenge.set_id)
        .where(Challenge.id.in_(chall_ids or {""}))
        .order_by(ChallengeSet.theme, ChallengeSet.label, Challenge.position, Challenge.id)))
    columns = [{"id": c.id, "title": tr(c.title, "fr"), "points": c.points,
                "solved": sum(1 for u in people if (cells.get((u.id, c.id)) or {}).get("solved_at"))}
               for c in challenges]

    rows = []
    for u in people:
        row_cells = []
        for col in columns:
            c = cells.get((u.id, col["id"]))
            state = "none" if c is None else ("solved" if c["solved_at"] else "tried")
            row_cells.append({"state": state, "attempts": (c or {}).get("attempts", 0),
                              "at": (c or {}).get("solved_at") or (c or {}).get("last")})
        user_cells = [c for (uid, _), c in cells.items() if uid == u.id]
        rows.append({"id": u.id, "name": u.name, "email": u.email, "score": score.get(u.id, 0),
                     "solved": sum(1 for c in row_cells if c["state"] == "solved"),
                     "last": max((c["last"] for c in user_cells if c.get("last")), default=None),
                     "cells": row_cells})
    rows.sort(key=lambda r: (-r["score"], r["name"].lower(), r["id"]))

    # Score cumulé (tous les membres du périmètre)
    running, series = 0, []
    for _, _, pts, at in solves:
        running += pts
        series.append((at, running))
    if scope.event is not None:
        start, end = as_utc(scope.event.starts_at), min(as_utc(scope.event.ends_at), now)
    else:
        start, end = (as_utc(solves[0][3]) if solves else now), now
    if end <= start:
        end = as_utc(scope.event.ends_at) if scope.event is not None else start
    chart = _chart(series, start, end) if series else None

    names = {u.id: u.name for u in people}
    failures = [{"name": names.get(s.user_id, "?"), "challenge": s.challenge_id, "at": s.created_at,
                 "answer": _short(s.answer), "kind": s.kind.value}
                for s in db.scalars(select(Submission).where(
                    _event_cond(Submission.event_id, scope), Submission.user_id.in_(ids),
                    Submission.correct.is_(False)).order_by(Submission.id.desc()).limit(RECENT_FAILURES))]

    alerts = []
    for s in db.scalars(select(Submission).where(
            _event_cond(Submission.event_id, scope), Submission.user_id.in_(ids), Submission.correct.is_(False),
            Submission.kind == SubmissionKind.flag).order_by(Submission.id.desc()).limit(ALERT_SCAN)):
        if isinstance(s.answer, dict) and isinstance(s.answer.get("shared_from"), int):
            alerts.append({"name": names.get(s.user_id, "?"), "from_id": s.answer["shared_from"],
                           "challenge": s.challenge_id, "at": s.created_at})
            if len(alerts) >= ALERTS:
                break
    if alerts:
        owners = dict(db.execute(select(User.id, User.name).where(User.id.in_({a["from_id"] for a in alerts}))).all())
        for a in alerts:
            a["from"] = owners.get(a["from_id"], "?")

    active_mine = db.scalar(select(func.count()).select_from(Instance).where(
        Instance.state.in_(ACTIVE), Instance.user_id.in_(ids))) or 0
    hosts = [{"name": name, "active": n} for name, n in db.execute(
        select(Host.name, func.count(Instance.id)).outerjoin(
            Instance, (Instance.host_id == Host.id) & Instance.state.in_(ACTIVE))
        .group_by(Host.id, Host.name).order_by(Host.name))]

    quizzes = []
    labels = dict(db.execute(select(ChallengeSet.id, ChallengeSet.label)).all())
    for a in db.scalars(select(QuizAttempt).where(
            _event_cond(QuizAttempt.event_id, scope), QuizAttempt.user_id.in_(ids), QuizAttempt.archived_at.is_(None))
            .order_by(QuizAttempt.set_id, QuizAttempt.started_at)):
        running = a.state == QuizState.started
        quizzes.append({"name": names.get(a.user_id, "?"), "set": labels.get(a.set_id) or a.set_id, "set_id": a.set_id,
                        "state": a.state.value, "started_at": a.started_at, "submitted_at": a.submitted_at,
                        "remaining": max(0, int((as_utc(a.deadline_at) - now).total_seconds())) if running else None})

    return {
        "quizzes": quizzes,
        "people": len(people), "active_people": sum(1 for r in rows if r["last"]),
        "columns": columns, "rows": rows, "chart": chart, "failures": failures, "alerts": alerts,
        "instances": active_mine, "hosts": hosts, "generated_at": now,
        "event": events.event_summary(db, scope.event) if scope.event is not None else None,
    }


def _cell(value: str) -> str:
    """Neutralise les formules quand le fichier est ouvert dans un tableur (=, +, -, @…)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", chr(9), chr(13)) else value


def export_csv(db: Session, scope: Scope) -> str:
    """``nom, email, classe, score, nb_resolus``, puis pour chaque challenge ``résolu, horodatage, tentatives``
    (docs/specs.md §8). Horodatages en UTC (ISO 8601). UTF-8 avec BOM pour Excel."""
    data = build(db, scope)
    ids = [r["id"] for r in data["rows"]] or [0]
    classes: dict[int, list[str]] = {}
    for uid, name in db.execute(select(Membership.user_id, SchoolClass.name)
                                .join(SchoolClass, SchoolClass.id == Membership.class_id)
                                .where(Membership.user_id.in_(ids)).order_by(SchoolClass.name)):
        classes.setdefault(uid, []).append(name)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    head = ["nom", "email", "classe", "score", "nb_resolus"]
    for c in data["columns"]:
        head += [_cell(f"{c['id']} resolu"), _cell(f"{c['id']} horodatage"), _cell(f"{c['id']} tentatives")]
    w.writerow(head)
    for r in data["rows"]:
        line = [_cell(r["name"]), _cell(r["email"]), _cell(" / ".join(classes.get(r["id"], []))), r["score"], r["solved"]]
        for cell in r["cells"]:
            solved = cell["state"] == "solved"
            line += [1 if solved else 0, as_utc(cell["at"]).strftime("%Y-%m-%dT%H:%M:%SZ") if solved else "",
                     cell["attempts"]]
        w.writerow(line)
    return chr(0xFEFF) + buf.getvalue()  # BOM : Excel reconnaît l'UTF-8
