"""Pages étudiant : catalogue, énoncé, soumission, classement."""
from __future__ import annotations

import re
from urllib.parse import quote
from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import events, notify, quiz, realtime
from . import instances as inst_svc
from . import play
from .auth import require_user
from .config import Settings
from .deps import OptInt, get_app_settings, get_db
from .models import Role, SchoolClass, User
from .routes_auth import public_base, render
from .routes_quiz import quiz_page

router = APIRouter()

SUBMIT_LIMIT = 15       # réponses par minute, par étudiant et par challenge
SUBMIT_WINDOW = 60
_SAFE_DOWNLOAD = re.compile(r"[^A-Za-z0-9._-]")


def _lang(user: User) -> str:
    return user.locale if user.locale in play.LANGS else "fr"


def _not_found() -> HTTPException:
    return HTTPException(404, "Introuvable")


def _event(db: Session, user: User):
    return events.active_event(db, user)


@router.get("/")
def home(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)) -> Response:
    lang = _lang(user)
    event = _event(db, user)
    exam = events.is_exam(event)
    return render(request, "home.html", user=user, themes=notify.catalog(db, user, event), lang=lang, event=event,
                  exam=exam, score=None if exam else play.user_score(db, user.id, event.id if event else None),
                  upcoming=events.upcoming_events(db, user))


@router.get("/about")
def about(request: Request, user: User = Depends(require_user)) -> Response:
    return render(request, "about.html", user=user)


@router.get("/sets/{set_id}")
def set_page(request: Request, set_id: str, user: User = Depends(require_user), db: Session = Depends(get_db),
             settings: Settings = Depends(get_app_settings)) -> Response:
    s = play.get_visible_set(db, set_id)
    if s is None:
        raise _not_found()
    return _set_view(request, db, settings, user, s)


def _set_view(request: Request, db: Session, settings: Settings, user: User, s, *, focus: str | None = None,
              status: int = 200, **focus_ctx) -> Response:
    """Page d'un sujet : en-tête puis une cellule par challenge. focus/focus_ctx : résultat d'une réponse à afficher
    dans la cellule du challenge concerné."""
    lang = _lang(user)
    event = _event(db, user)
    items = [c for c in play.visible_challenges(db, event) if c.set_id == s.id]
    if event is not None and not items:
        raise _not_found()
    intro = play.statement_html(settings.challs_dir, s.path, lang, platform_url=public_base(request, settings), user=user)
    if s.quiz_duration:
        return quiz_page(request, db, settings, user, s, event, items, intro)
    cells, boxes = [], {}
    for ch in items:
        ctx = _challenge_context(request, db, settings, user, ch, event=event,
                                 **(focus_ctx if ch.id == focus else {}))
        cells.append(ctx)
        if ctx["plan"] is not None and ctx["plan"].box not in boxes:  # une box partagée par le sujet : une seule fois
            boxes[ctx["plan"].box] = {"plan": ctx["plan"], "instance": ctx["instance"], "challenge_id": ch.id}
    return render(request, "set.html", status=status, user=user, set=s, intro=intro, cells=cells,
                  boxes=list(boxes.values()), lang=lang, event=event, exam=events.is_exam(event),
                  done=sum(1 for c in cells if c["solved"] or c["submitted"]),
                  total_points=sum(c["ch"].points for c in cells),
                  agent_enabled=request.app.state.agent is not None, current_set=s.id)


_UNSET = object()


def _challenge_context(request: Request, db: Session, settings: Settings, user: User, ch, *, event=_UNSET,
                       **extra) -> dict:
    lang = _lang(user)
    spec = ch.spec.get("validation") or {}
    if event is _UNSET:
        event = _event(db, user)
    eid = event.id if event is not None else None
    exam_qcm = play.is_exam_qcm(ch, event)
    try:
        plan = inst_svc.box_plan(ch, settings)
    except inst_svc.InstanceError:
        plan = None
    instance = inst_svc.active_for_box(db, user.id, plan.box) if plan else None
    ctx = {
        "plan": plan, "instance": instance, "agent_enabled": request.app.state.agent is not None,
        "ch": ch, "title": play.tr(ch.title, lang), "lang": lang,
        "statement": play.statement_html(settings.challs_dir, ch.path, lang,
                                         platform_url=public_base(request, settings), user=user,
                                         box=inst_svc.statement_box(instance)),
        "hints": [play.tr(h, lang) for h in (ch.spec.get("hints") or [])],
        "files": play.attached_files(ch),
        "event": event, "exam_qcm": exam_qcm,
        "solved": False if exam_qcm else play.is_solved(db, user.id, ch.id, eid),
        "submitted": exam_qcm and ch.id in play.submitted_qcm_ids(db, user.id, eid),
        "blocked": play.submit_block_reason(ch),
        "attempts": play.attempts_count(db, user.id, ch.id, eid),
        "max_attempts": None if exam_qcm else play.max_attempts(ch),
        "kind": ch.validation_type.value,
        "question": play.tr(spec.get("question"), lang),
        "choices": play.qcm_choices(ch, lang) if ch.validation_type.value == "qcm" else [],
        "multiple": play.qcm_multiple(ch) if ch.validation_type.value == "qcm" else False,
        "outcome": None, "picked": play.last_picks(db, user.id, ch.id, eid) if exam_qcm else set(),
    }
    ctx.update(extra)
    return ctx


@router.get("/c/{challenge_id}")
def challenge_page(request: Request, challenge_id: str, user: User = Depends(require_user),
                   db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    ch = play.get_visible_challenge(db, challenge_id, _event(db, user))
    if ch is None:
        raise _not_found()
    if ch.set.quiz_duration:  # questions visibles seulement une fois le chrono lancé, sur la page du questionnaire
        return RedirectResponse(f"/sets/{quote(ch.set_id)}", status_code=303)
    ctx = _challenge_context(request, db, settings, user, ch)
    return render(request, "challenge.html", user=user, c=ctx, current_set=ch.set_id, **ctx)


@router.post("/c/{challenge_id}/answer")
def answer(request: Request, challenge_id: str, flag: str = Form(""), choice: list[int] = Form(default=[]),
           back: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db),
           settings: Settings = Depends(get_app_settings)) -> Response:
    event = _event(db, user)
    ch = play.get_visible_challenge(db, challenge_id, event)
    if ch is None:
        raise _not_found()
    limiter = request.app.state.rate_limiter
    key = f"submit:{user.id}:{ch.id}"
    if limiter.blocked(key, SUBMIT_LIMIT, SUBMIT_WINDOW):
        outcome, status = play.Outcome("blocked", "Trop de réponses d'affilée. Patientez une minute."), 429
    else:
        limiter.hit(key, SUBMIT_WINDOW)
        outcome, status = play.submit(db, user, ch, flag=flag, choices=choice,
                                      secret=settings.secret_key.get_secret_value(), event=event), 200
        if outcome.status in ("correct", "wrong", "submitted"):  # quelque chose a été enregistré
            realtime.publish(db, request.app.state.hub, realtime.message(
                "sub", user_id=user.id, event_id=event.id if event else None, exam=events.is_exam(event)))
    if back == "set":  # réponse depuis la page du sujet : on y revient, résultat dans la cellule (ancre du formulaire)
        return _set_view(request, db, settings, user, ch.set, focus=ch.id, status=status, outcome=outcome,
                         picked=set(choice))
    ctx = _challenge_context(request, db, settings, user, ch, outcome=outcome, picked=set(choice))
    return render(request, "challenge.html", status=status, user=user, c=ctx, current_set=ch.set_id, **ctx)


@router.get("/c/{challenge_id}/files/{name:path}")
def download(challenge_id: str, name: str, user: User = Depends(require_user), db: Session = Depends(get_db),
             settings: Settings = Depends(get_app_settings)) -> Response:
    event = _event(db, user)
    ch = play.get_visible_challenge(db, challenge_id, event)
    if ch is not None and ch.set.quiz_duration and quiz.current_attempt(
            db, user.id, ch.set_id, event.id if event is not None else None) is None:
        ch = None  # pièces jointes d'un questionnaire : après le démarrage seulement
    path = play.resolve_attachment(settings.challs_dir, ch, name) if ch else None
    if path is None:
        raise _not_found()
    # Toujours en téléchargement, jamais affiché dans le navigateur : un fichier joint peut contenir du HTML.
    return FileResponse(path, media_type="application/octet-stream", filename=_SAFE_DOWNLOAD.sub("_", path.name),
                        content_disposition_type="attachment")


@router.post("/account/locale")
def set_locale(lang: str = Form(...), user: User = Depends(require_user), db: Session = Depends(get_db)) -> Response:
    if lang not in play.LANGS:
        raise HTTPException(400, "Langue inconnue")
    user.locale = lang
    db.commit()
    return RedirectResponse("/account", status_code=303)


def _parse_day(value: str | None, end: bool = False) -> datetime | None:
    try:
        d = date.fromisoformat(value or "")
    except ValueError:
        return None
    from datetime import timedelta
    start = datetime.combine(d, time.min, tzinfo=timezone.utc)
    return start + timedelta(days=1) if end else start  # la date de fin est incluse


@router.get("/scoreboard")
def scoreboard(request: Request, class_id: OptInt = None, since: str | None = None, until: str | None = None,
               event_id: OptInt = None, user: User = Depends(require_user),
               db: Session = Depends(get_db)) -> Response:
    # En examen, aucun classement n'est visible pendant que l'event est actif (docs/specs.md §4).
    if events.is_exam(_event(db, user)) and user.role != Role.teacher:
        return render(request, "scoreboard.html", user=user, hidden=True, rows=[], classes=[], event_choices=[],
                      class_id=None, event_id=None, since="", until="", me=user.id)
    choices = events.scoreboard_events(db, user)
    if event_id is not None and event_id not in {e.id for e in choices}:
        raise _not_found()
    rows = play.scoreboard(db, class_id=class_id, since=_parse_day(since), until=_parse_day(until, end=True),
                           event_id=event_id)
    classes = list(db.scalars(select(SchoolClass).where(SchoolClass.archived_at.is_(None)).order_by(SchoolClass.name)))
    return render(request, "scoreboard.html", user=user, hidden=False, rows=rows, classes=classes, class_id=class_id,
                  event_choices=choices, event_id=event_id, since=since or "", until=until or "", me=user.id)
