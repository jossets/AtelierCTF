"""Interface enseignant : classes, import, events, questionnaires, réglages (docs/specs.md §3, §4, §5.5).

Pages HTML classiques (formulaires + redirection), sans JavaScript obligatoire. Elles réutilisent les services de
l'API ``/api/teacher`` (``routes_teacher``) : mêmes règles, mêmes erreurs. Toutes les routes exigent un enseignant ;
le jeton CSRF est vérifié par la dépendance globale de l'application.
"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import accounts, events, instances, notify, quiz, realtime
from .auth import platform_open, require_teacher, set_platform_open
from .config import Settings
from .deps import get_app_settings, get_db
from .models import (
    Challenge,
    ChallengeSet,
    Event,
    EventMode,
    Membership,
    NetworkPolicy,
    QuizAttempt,
    Role,
    SchoolClass,
    User,
)
from .routes_auth import render
from .routes_teacher import issue_reset_link, run_import

router = APIRouter(prefix="/teacher", dependencies=[Depends(require_teacher)])

# Messages affichés après une action (le paramètre ?ok= ne contient qu'un code : rien n'est reflété dans la page).
NOTICES = {
    "platform": "Réglage de la plateforme enregistré.",
    "policy": "Politique réseau enregistrée (elle s'applique aux prochaines instances).",
    "class": "Classe créée.",
    "code": "Code de classe mis à jour.",
    "event": "Event enregistré.",
    "deleted": "Event supprimé.",
    "reset": "Questionnaire réinitialisé.",
    "msg": "Message diffusé.",
    "msg-end": "Message retiré.",
}


def _redirect(url: str, ok: str | None = None) -> RedirectResponse:
    return RedirectResponse(url + (f"?ok={ok}" if ok in NOTICES else ""), status_code=303)


def _error(request: Request, user: User, message: str, status: int = 400) -> Response:
    return render(request, "message.html", status=status, user=user, title="Action impossible", message=message)


def _get(db: Session, model, ident):
    obj = db.get(model, ident)
    if obj is None:
        raise HTTPException(404, "Introuvable")
    return obj


# --------------------------------------------------------------------------- accueil et réglages

@router.get("")
def home(request: Request, ok: str | None = None, user: User = Depends(require_teacher),
         db: Session = Depends(get_db)) -> Response:
    counts = dict(db.execute(select(Membership.class_id, func.count()).group_by(Membership.class_id)).all())
    classes = [{"c": c, "members": counts.get(c.id, 0)}
               for c in db.scalars(select(SchoolClass).where(SchoolClass.archived_at.is_(None))
                                   .order_by(SchoolClass.name))]
    evs = [events.event_summary(db, e) for e in db.scalars(select(Event).order_by(Event.starts_at.desc()).limit(10))]
    return render(request, "teacher_home.html", user=user, notice=NOTICES.get(ok or ""), classes=classes, events=evs,
                  open=platform_open(db), policy=instances.network_policy(db),
                  broadcasts=notify.active_broadcasts(db), durations=notify.DURATIONS_HOURS)


# --------------------------------------------------------------------------- messages aux étudiants

def _parse_target(target: str) -> tuple[int | None, int | None]:
    """« all », « class:<id> » ou « event:<id> » -> (class_id, event_id)."""
    kind, _, ident = target.partition(":")
    if kind == "all" and not ident:
        return None, None
    if kind in ("class", "event") and ident.isdigit():
        return (int(ident), None) if kind == "class" else (None, int(ident))
    raise HTTPException(400, "Destinataires inconnus")


@router.post("/broadcast")
def broadcast(request: Request, text: str = Form(""), target: str = Form("all"), hours: int = Form(4),
              user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> Response:
    class_id, event_id = _parse_target(target)
    try:
        notify.create_broadcast(db, notify.BroadcastData(text=text, hours=hours, class_id=class_id, event_id=event_id),
                                user)
    except notify.BroadcastError as exc:
        db.rollback()
        return _error(request, user, exc.message, exc.status)
    db.commit()
    realtime.publish(db, request.app.state.hub, realtime.message("msg", user_id=user.id, event_id=event_id))
    return _redirect("/teacher", "msg")


@router.post("/broadcast/{broadcast_id}/end")
def broadcast_end(request: Request, broadcast_id: int, user: User = Depends(require_teacher),
                  db: Session = Depends(get_db)) -> Response:
    if not notify.end_broadcast(db, broadcast_id):
        raise HTTPException(404, "Introuvable")
    db.commit()
    realtime.publish(db, request.app.state.hub, realtime.message("msg", user_id=user.id))
    return _redirect("/teacher", "msg-end")


@router.post("/platform")
def platform_setting(open: str = Form(""), db: Session = Depends(get_db)) -> Response:
    set_platform_open(db, open == "1")
    db.commit()
    return _redirect("/teacher", "platform")


@router.post("/network-policy")
def network_policy(policy: str = Form(...), db: Session = Depends(get_db)) -> Response:
    if policy not in ("isolated", "internet"):
        raise HTTPException(400, "Politique inconnue")
    instances.set_network_policy(db, policy)
    db.commit()
    return _redirect("/teacher", "policy")


# --------------------------------------------------------------------------- classes

@router.post("/classes")
def create_class(request: Request, name: str = Form(""), user: User = Depends(require_teacher),
                 db: Session = Depends(get_db)) -> Response:
    try:
        cls = accounts.create_class(db, name)
        db.commit()
    except accounts.AccountError as exc:
        db.rollback()
        return _error(request, user, str(exc), 409)
    return _redirect(f"/teacher/classes/{cls.id}", "class")


@router.get("/classes/{class_id}")
def class_page(request: Request, class_id: int, ok: str | None = None, user: User = Depends(require_teacher),
               db: Session = Depends(get_db)) -> Response:
    cls = _get(db, SchoolClass, class_id)
    members = list(db.scalars(select(User).join(Membership, Membership.user_id == User.id)
                              .where(Membership.class_id == cls.id).order_by(User.name, User.id)))
    return render(request, "teacher_class.html", user=user, notice=NOTICES.get(ok or ""), cls=cls, members=members,
                  max_mb=accounts.ROSTER_MAX_BYTES // 1_000_000 or 1)


@router.post("/classes/{class_id}/join-code")
def join_code(class_id: int, action: str = Form(...), db: Session = Depends(get_db)) -> Response:
    cls = _get(db, SchoolClass, class_id)
    if action not in ("on", "off"):
        raise HTTPException(400, "Action inconnue")
    accounts.regenerate_join_code(db, cls, enabled=action == "on")
    db.commit()
    return _redirect(f"/teacher/classes/{cls.id}", "code")


@router.post("/classes/{class_id}/import")
def import_page(request: Request, background: BackgroundTasks, class_id: int, file: UploadFile = File(...),
                send_email: str = Form(""), user: User = Depends(require_teacher), db: Session = Depends(get_db),
                settings: Settings = Depends(get_app_settings)) -> Response:
    cls = _get(db, SchoolClass, class_id)
    data = file.file.read(accounts.ROSTER_MAX_BYTES + 1)
    try:
        rows, base, queued = run_import(request, background, cls, data, send_email == "1", user, db, settings)
    except HTTPException as exc:
        errors = exc.detail.get("errors") if isinstance(exc.detail, dict) else [str(exc.detail)]
        return render(request, "teacher_import.html", status=exc.status_code, user=user, cls=cls, errors=errors,
                      rows=[], queued=False)
    shown = [{"name": r.name, "email": r.email, "status": accounts._STATUS_FR[r.status],
              "link": accounts.link_url(base, r.token) if r.token else None} for r in rows]
    return render(request, "teacher_import.html", user=user, cls=cls, errors=[], rows=shown, queued=queued)


@router.post("/users/{user_id}/reset-link")
def reset_link_page(request: Request, background: BackgroundTasks, user_id: int, back: int = Form(0),
                    send_email: str = Form(""), user: User = Depends(require_teacher), db: Session = Depends(get_db),
                    settings: Settings = Depends(get_app_settings)) -> Response:
    target = _get(db, User, user_id)
    if target.anonymized_at is not None:
        raise HTTPException(404, "Introuvable")
    out = issue_reset_link(request, background, target, send_email == "1", user, db, settings)
    return render(request, "teacher_link.html", user=user, target=target, link=out.link, expires=out.expires_at,
                  purpose=out.purpose, queued=out.email_queued, back=back or None)


# --------------------------------------------------------------------------- events

def _parse_local(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.strip()).replace(tzinfo=timezone.utc)  # saisie en UTC (indiqué au formulaire)
    except ValueError:
        raise events.EventError("Date invalide.", 422) from None


def _challenge_groups(db: Session) -> list[dict]:
    groups: dict[str, dict] = {}
    for c in db.scalars(select(Challenge).join(ChallengeSet, ChallengeSet.id == Challenge.set_id)
                        .where(Challenge.active.is_(True), ChallengeSet.active.is_(True))
                        .order_by(ChallengeSet.theme, ChallengeSet.label, Challenge.position, Challenge.id)):
        g = groups.setdefault(c.set_id, {"id": c.set_id, "label": c.set.label or c.set_id, "theme": c.set.theme or "",
                                         "timed": bool(c.set.quiz_duration), "chs": []})
        title = c.title.get("fr") if isinstance(c.title, dict) else str(c.title or "")
        g["chs"].append({"id": c.id, "title": title or c.id, "points": c.points, "visibility": c.visibility.value})
    return list(groups.values())


def _event_form(request: Request, db: Session, user: User, event: dict | None, error: str | None = None,
                status: int = 200) -> Response:
    classes = list(db.scalars(select(SchoolClass).where(SchoolClass.archived_at.is_(None)).order_by(SchoolClass.name)))
    return render(request, "teacher_event.html", status=status, user=user, event=event_to_form(event), error=error,
                  classes=classes, groups=_challenge_groups(db))


@router.get("/events")
def events_list(request: Request, ok: str | None = None, user: User = Depends(require_teacher),
                db: Session = Depends(get_db)) -> Response:
    evs = [events.event_summary(db, e) for e in db.scalars(select(Event).order_by(Event.starts_at.desc()))]
    return render(request, "teacher_events.html", user=user, notice=NOTICES.get(ok or ""), events=evs)


@router.get("/events/new")
def event_new(request: Request, user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> Response:
    return _event_form(request, db, user, None)


@router.get("/events/{event_id}")
def event_edit(request: Request, event_id: int, ok: str | None = None, user: User = Depends(require_teacher),
               db: Session = Depends(get_db)) -> Response:
    event = _get(db, Event, event_id)
    return _event_form(request, db, user, events.event_summary(db, event))


def _read_event(form) -> events.EventData:
    mode = form.get("mode")
    policy = form.get("network_policy") or None
    if mode not in {m.value for m in EventMode} or (policy and policy not in {p.value for p in NetworkPolicy}):
        raise events.EventError("Mode ou politique réseau inconnu.", 422)
    try:
        class_ids = [int(v) for v in form.getlist("class_id")]
    except ValueError:
        raise events.EventError("Classe invalide.", 422) from None
    emails = [e for e in str(form.get("emails") or "").replace(",", "\n").splitlines() if e.strip()]
    name = str(form.get("name") or "").strip()
    if not name or len(name) > 200:
        raise events.EventError("Donnez un nom à l'event (200 caractères au plus).", 422)
    return events.EventData(
        name=name, mode=EventMode(mode), starts_at=_parse_local(str(form.get("starts_at") or "")),
        ends_at=_parse_local(str(form.get("ends_at") or "")), network_policy=NetworkPolicy(policy) if policy else None,
        class_ids=class_ids, user_emails=emails, challenge_ids=[str(v) for v in form.getlist("challenge_id")])


@router.post("/events/save")
async def event_save(request: Request, user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> Response:
    form = await request.form()
    raw_id = str(form.get("event_id") or "")
    event = db.get(Event, int(raw_id)) if raw_id.isdigit() else None
    if raw_id and event is None:
        raise HTTPException(404, "Introuvable")
    try:
        saved = events.save_event(db, _read_event(form), event, created_by=user.id)
    except events.EventError as exc:
        db.rollback()
        # on réaffiche la saisie : les valeurs reviennent telles qu'envoyées
        shown = {"id": event.id if event else None, "name": form.get("name"), "mode": form.get("mode"),
                 "network_policy": form.get("network_policy") or None,
                 "starts_at": _local_or_none(form.get("starts_at")), "ends_at": _local_or_none(form.get("ends_at")),
                 "class_ids": [int(v) for v in form.getlist("class_id") if str(v).isdigit()],
                 "user_emails": [e for e in str(form.get("emails") or "").replace(",", "\n").splitlines() if e.strip()],
                 "challenge_ids": [str(v) for v in form.getlist("challenge_id")]}
        return _event_form(request, db, user, shown, error=exc.message, status=exc.status)
    return _redirect(f"/teacher/events/{saved.id}", "event")


def _local_or_none(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None


@router.post("/events/{event_id}/delete")
def event_delete(request: Request, event_id: int, user: User = Depends(require_teacher),
                 db: Session = Depends(get_db)) -> Response:
    event = _get(db, Event, event_id)
    try:
        events.delete_event(db, event)
    except events.EventError as exc:
        return _error(request, user, exc.message, exc.status)
    return _redirect("/teacher/events", "deleted")


# --------------------------------------------------------------------------- questionnaires chronométrés

@router.get("/quiz")
def quiz_page(request: Request, ok: str | None = None, set_id: str | None = None, user: User = Depends(require_teacher),
              db: Session = Depends(get_db)) -> Response:
    sets = list(db.scalars(select(ChallengeSet).where(ChallengeSet.quiz_duration.is_not(None), ChallengeSet.active.is_(True))
                           .order_by(ChallengeSet.theme, ChallengeSet.label)))
    counts = dict(db.execute(select(QuizAttempt.set_id, func.count()).where(QuizAttempt.archived_at.is_(None))
                             .group_by(QuizAttempt.set_id)).all())
    classes = list(db.scalars(select(SchoolClass).where(SchoolClass.archived_at.is_(None)).order_by(SchoolClass.name)))
    evs = list(db.scalars(select(Event).order_by(Event.starts_at.desc()).limit(50)))
    return render(request, "teacher_quiz.html", user=user, notice=NOTICES.get(ok or ""), sets=sets, counts=counts,
                  classes=classes, events=evs, set_id=set_id)


@router.post("/quiz/reset")
def quiz_reset(request: Request, set_id: str = Form(...), class_id: str = Form(""), event_id: str = Form(""),
               emails: str = Form(""), user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> Response:
    ids: set[int] = set()
    if class_id.isdigit():
        cls = _get(db, SchoolClass, int(class_id))
        ids |= set(db.scalars(select(Membership.user_id).where(Membership.class_id == cls.id)))
    wanted = sorted({e.strip().lower() for e in emails.replace(",", "\n").splitlines() if e.strip()})
    if wanted:
        found = dict(db.execute(select(User.email, User.id).where(User.email.in_(wanted))).all())
        missing = [e for e in wanted if e not in found]
        if missing:
            return _error(request, user, f"Comptes inconnus : {', '.join(missing[:10])}", 422)
        ids |= set(found.values())
    if not ids:
        return _error(request, user, "Choisissez une classe ou saisissez au moins un e-mail.", 422)
    eid = int(event_id) if event_id.isdigit() else None
    if eid is not None:
        _get(db, Event, eid)
    try:
        quiz.reset(db, user, set_id, sorted(ids), eid)
    except quiz.QuizError as exc:
        return _error(request, user, exc.message, exc.status)
    for uid in sorted(ids):
        realtime.publish(db, request.app.state.hub, realtime.message("sub", user_id=uid, event_id=eid))
    return _redirect("/teacher/quiz", "reset")


# --------------------------------------------------------------------------- utilitaires de gabarit

def event_to_form(event: dict | None) -> dict:
    """Valeurs initiales du formulaire d'event, au format ``datetime-local`` (UTC)."""
    if event is None:
        return {}
    def fmt(d):
        return d.strftime("%Y-%m-%dT%H:%M") if d else ""
    return {**event, "starts_local": fmt(event.get("starts_at")), "ends_local": fmt(event.get("ends_at"))}
