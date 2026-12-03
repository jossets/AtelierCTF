"""API enseignant : classes, import CSV, liens de réinitialisation, ouverture de la plateforme.

Les requêtes qui modifient quelque chose portent l'en-tête ``X-CSRF-Token`` (htmx : ``hx-headers``).
Les liens en clair ne sont renvoyés qu'une fois, dans la réponse : la base n'en garde que le hachage.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import accounts, dashboard, events, instances, quiz, realtime
from .auth import as_utc, platform_open, require_teacher, set_platform_open
from .config import Settings
from .deps import get_app_settings, get_db
from .mailer import link_message, send_all
from .models import Event, EventMode, Membership, NetworkPolicy, SchoolClass, TokenPurpose, User
from .routes_auth import public_base

router = APIRouter(prefix="/api/teacher", dependencies=[Depends(require_teacher)])


class ClassIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    join_code: bool = True


class ClassOut(BaseModel):
    id: int
    name: str
    join_code: str | None
    members: int
    archived: bool


class JoinCodeIn(BaseModel):
    enabled: bool = True


class LinkIn(BaseModel):
    send_email: bool = False


class LinkOut(BaseModel):
    link: str
    expires_at: datetime
    purpose: str
    email_queued: bool


class PlatformIn(BaseModel):
    open: bool


class NetworkPolicyIn(BaseModel):
    policy: str = Field(pattern="^(isolated|internet)$")


def _class_out(db: Session, cls: SchoolClass) -> ClassOut:
    n = db.scalar(select(func.count()).select_from(Membership).where(Membership.class_id == cls.id)) or 0
    return ClassOut(id=cls.id, name=cls.name, join_code=cls.join_code, members=n, archived=cls.archived_at is not None)


def _get_class(db: Session, class_id: int) -> SchoolClass:
    cls = db.get(SchoolClass, class_id)
    if cls is None:
        raise HTTPException(404, "classe inconnue")
    return cls


@router.get("/classes")
def list_classes(db: Session = Depends(get_db)) -> list[ClassOut]:
    return [_class_out(db, c) for c in db.scalars(select(SchoolClass).order_by(SchoolClass.name))]


@router.post("/classes", status_code=201)
def create_class(body: ClassIn, db: Session = Depends(get_db)) -> ClassOut:
    try:
        cls = accounts.create_class(db, body.name, with_join_code=body.join_code)
        db.commit()
    except accounts.AccountError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from None
    return _class_out(db, cls)


@router.post("/classes/{class_id}/join-code")
def set_join_code(class_id: int, body: JoinCodeIn, db: Session = Depends(get_db)) -> ClassOut:
    cls = _get_class(db, class_id)
    accounts.regenerate_join_code(db, cls, enabled=body.enabled)
    db.commit()
    return _class_out(db, cls)


def run_import(request: Request, background: BackgroundTasks, cls: SchoolClass, data: bytes, send_email: bool,
               teacher: User, db: Session, settings: Settings) -> tuple[list, str, bool]:
    """Importe « nom,email ». Tout ou rien : la moindre ligne invalide annule l'import. (lignes, base des liens, e-mails ?)"""
    entries, errors = accounts.parse_roster(data)
    if errors:
        raise HTTPException(422, {"errors": errors})
    if not entries:
        raise HTTPException(422, {"errors": ["Aucune ligne à importer."]})
    rows = accounts.import_roster(db, cls, entries, settings, created_by=teacher.id)
    db.commit()

    base = public_base(request, settings)
    mailer = request.app.state.mailer
    queued = bool(send_email and mailer)
    if queued:
        msgs = [(r.email, *link_message(r.name, accounts.link_url(base, r.token), "activation",
                                        settings.activation_ttl_hours)) for r in rows if r.token]
        background.add_task(send_all, mailer, msgs)
    return rows, base, queued


@router.post("/classes/{class_id}/import", response_model=None)
def import_roster(request: Request, background: BackgroundTasks, class_id: int,
                  file: UploadFile = File(...), send_email: bool = False, format: str = "json",
                  teacher: User = Depends(require_teacher), db: Session = Depends(get_db),
                  settings: Settings = Depends(get_app_settings)) -> Response | dict:
    cls = _get_class(db, class_id)
    data = file.file.read(accounts.ROSTER_MAX_BYTES + 1)
    rows, base, queued = run_import(request, background, cls, data, send_email, teacher, db, settings)
    if format == "csv":
        return Response(accounts.roster_csv(rows, base), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="import-classe-{cls.id}.csv"',
                                 "Cache-Control": "no-store"})
    return {
        "class": _class_out(db, cls).model_dump(),
        "email_queued": queued,
        "rows": [{"name": r.name, "email": r.email, "status": r.status,
                  "link": accounts.link_url(base, r.token) if r.token else None} for r in rows],
    }


def issue_reset_link(request: Request, background: BackgroundTasks, user: User, send_email: bool, teacher: User,
                     db: Session, settings: Settings) -> LinkOut:
    purpose = TokenPurpose.activation if user.password_hash is None else TokenPurpose.reset
    token, row = accounts.issue_link(db, user, purpose, settings, created_by=teacher.id)
    db.commit()
    link = accounts.link_url(public_base(request, settings), token)
    mailer = request.app.state.mailer
    queued = bool(send_email and mailer)
    if queued:
        hours = settings.activation_ttl_hours if purpose == TokenPurpose.activation else settings.reset_ttl_hours
        background.add_task(send_all, mailer, [(user.email, *link_message(user.name, link, purpose.value, hours))])
    return LinkOut(link=link, expires_at=row.expires_at, purpose=purpose.value, email_queued=queued)


@router.post("/users/{user_id}/reset-link")
def reset_link(request: Request, background: BackgroundTasks, user_id: int, body: LinkIn,
               teacher: User = Depends(require_teacher), db: Session = Depends(get_db),
               settings: Settings = Depends(get_app_settings)) -> LinkOut:
    user = db.get(User, user_id)
    if user is None or user.anonymized_at is not None:
        raise HTTPException(404, "utilisateur inconnu")
    return issue_reset_link(request, background, user, body.send_email, teacher, db, settings)


@router.get("/platform")
def get_platform(db: Session = Depends(get_db)) -> dict:
    return {"open": platform_open(db)}


@router.get("/network-policy")
def get_network_policy(db: Session = Depends(get_db)) -> dict:
    return {"policy": instances.network_policy(db)}


@router.post("/network-policy")
def put_network_policy(body: NetworkPolicyIn, db: Session = Depends(get_db)) -> dict:
    """Politique des prochaines instances ; celles qui tournent gardent la leur (docs/specs.md §6.2)."""
    instances.set_network_policy(db, body.policy)
    db.commit()
    return {"policy": instances.network_policy(db)}


@router.post("/platform")
def put_platform(body: PlatformIn, db: Session = Depends(get_db)) -> dict:
    set_platform_open(db, body.open)
    db.commit()
    return {"open": platform_open(db)}


# --------------------------------------------------------------------------- events

class EventIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    mode: EventMode = EventMode.atelier
    starts_at: datetime
    ends_at: datetime
    network_policy: NetworkPolicy | None = None     # None : réglage global
    class_ids: list[int] | None = None               # None : inchangé (modification) ou vide (création)
    user_emails: list[str] | None = Field(default=None, max_length=2000)
    challenge_ids: list[str] | None = Field(default=None, max_length=2000)


def _get_event(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(404, "event inconnu")
    return event


def _event_data(body: EventIn, creating: bool) -> events.EventData:
    return events.EventData(
        name=body.name, mode=body.mode, starts_at=as_utc(body.starts_at), ends_at=as_utc(body.ends_at),
        network_policy=body.network_policy,
        class_ids=body.class_ids if body.class_ids is not None else ([] if creating else None),
        user_emails=body.user_emails if body.user_emails is not None else ([] if creating else None),
        challenge_ids=body.challenge_ids if body.challenge_ids is not None else ([] if creating else None))


def _event_call(fn):
    try:
        return fn()
    except events.EventError as exc:
        raise HTTPException(exc.status, exc.message) from None


@router.get("/events")
def list_events(db: Session = Depends(get_db)) -> list[dict]:
    return [events.event_summary(db, e) for e in db.scalars(select(Event).order_by(Event.starts_at.desc()))]


@router.post("/events", status_code=201)
def create_event(body: EventIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> dict:
    event = _event_call(lambda: events.save_event(db, _event_data(body, True), created_by=user.id))
    return events.event_summary(db, event)


@router.get("/events/{event_id}")
def get_event(event_id: int, db: Session = Depends(get_db)) -> dict:
    return events.event_summary(db, _get_event(db, event_id))


@router.put("/events/{event_id}")
def update_event(event_id: int, body: EventIn, db: Session = Depends(get_db)) -> dict:
    event = _get_event(db, event_id)
    _event_call(lambda: events.save_event(db, _event_data(body, False), event))
    return events.event_summary(db, event)


@router.delete("/events/{event_id}", status_code=204)
def remove_event(event_id: int, db: Session = Depends(get_db)) -> Response:
    _event_call(lambda: events.delete_event(db, _get_event(db, event_id)))
    return Response(status_code=204)


@router.get("/events/{event_id}/results")
def event_results(event_id: int, db: Session = Depends(get_db)) -> dict:
    """Scores en clair, y compris en examen (le masquage ne concerne que les étudiants)."""
    return events.results(db, _get_event(db, event_id))


def _csv_response(body: str, filename: str) -> Response:
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


@router.get("/events/{event_id}/export.csv")
def event_export(event_id: int, class_id: int | None = None, db: Session = Depends(get_db)) -> Response:
    """Par event (éventuellement restreint à une classe) : score, résolus, puis résolu/horodatage/tentatives par challenge."""
    event = _get_event(db, event_id)
    cls = _get_class(db, class_id) if class_id is not None else None
    return _csv_response(dashboard.export_csv(db, dashboard.Scope(event, cls)), f"event-{event.id}.csv")


@router.get("/classes/{class_id}/export.csv")
def class_export(class_id: int, db: Session = Depends(get_db)) -> Response:
    """Par classe : activité hors event de ses étudiants."""
    cls = _get_class(db, class_id)
    return _csv_response(dashboard.export_csv(db, dashboard.Scope(None, cls)), f"classe-{cls.id}.csv")


# --------------------------------------------------------------------------- questionnaires chronométrés

class QuizResetIn(BaseModel):
    set_id: str = Field(min_length=1, max_length=200)
    user_ids: list[int] = Field(default_factory=list, max_length=2000)
    class_id: int | None = None          # en plus de user_ids : toute la classe
    event_id: int | None = None          # None : tentatives hors event


@router.post("/quiz/reset")
def quiz_reset(request: Request, body: QuizResetIn, teacher: User = Depends(require_teacher),
               db: Session = Depends(get_db)) -> dict:
    """Archive les tentatives (historique conservé) et retire les points : les étudiants peuvent recommencer."""
    ids = set(body.user_ids)
    if body.class_id is not None:
        _get_class(db, body.class_id)
        ids |= set(db.scalars(select(Membership.user_id).where(Membership.class_id == body.class_id)))
    if body.event_id is not None:
        _get_event(db, body.event_id)
    try:
        n = quiz.reset(db, teacher, body.set_id, sorted(ids), body.event_id)
    except quiz.QuizError as exc:
        raise HTTPException(exc.status, exc.message) from None
    for uid in sorted(ids):
        realtime.publish(db, request.app.state.hub, realtime.message("sub", user_id=uid, event_id=body.event_id))
    return {"archived": n, "users": len(ids)}
