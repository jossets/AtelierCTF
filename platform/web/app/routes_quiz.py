"""Pages du questionnaire chronométré (docs/specs.md §5.5). Logique et règles de concurrence : ``quiz.py``."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from . import events, play, quiz, realtime
from .auth import as_utc, require_user
from .config import Settings
from .deps import get_app_settings, get_db
from .models import ChallengeSet, QuizState, User, utcnow
from .routes_auth import public_base, render

router = APIRouter()

SAVE_LIMIT = 120         # sauvegardes par minute et par questionnaire (sauvegarde automatique à chaque changement)
SAVE_WINDOW = 60


async def form_data(request: Request) -> FormData:
    return await request.form()


def _lang(user: User) -> str:
    return user.locale if user.locale in play.LANGS else "fr"


def _signal(request: Request, db: Session, done: quiz.Finalized | None) -> None:
    if done is not None:
        realtime.publish(db, request.app.state.hub, realtime.message(
            "sub", user_id=done.user_id, event_id=done.event_id, exam=done.exam))


def _context(db: Session, user: User, set_id: str):
    s = play.get_visible_set(db, set_id)
    if s is None or not s.quiz_duration:
        raise HTTPException(404, "Introuvable")
    event = events.active_event(db, user)
    chs = quiz.questions(db, s, event)
    if not chs:
        raise HTTPException(404, "Introuvable")
    return s, event, chs


def _answers_from_form(chs, form: FormData) -> dict:
    return quiz.clean_answers(
        chs,
        {ch.id: form.getlist(f"q.{ch.id}") for ch in chs},
        {ch.id: str(form.get(f"f.{ch.id}") or "") for ch in chs})


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def _back(s: ChallengeSet) -> RedirectResponse:
    return RedirectResponse(f"/sets/{quote(s.id)}", status_code=303)


def quiz_page(request: Request, db: Session, settings: Settings, user: User, s: ChallengeSet, event, chs,
              intro: str, error: str | None = None, status: int = 200) -> Response:
    """Page d'un jeu chronométré : présentation et bouton « Démarrer », questions en cours, ou résultat."""
    lang = _lang(user)
    eid = event.id if event is not None else None
    attempt = quiz.current_attempt(db, user.id, s.id, eid)
    _signal(request, db, quiz.finalize_if_overdue(db, attempt, secret=settings.secret_key.get_secret_value(),
                                                  grace=settings.quiz_grace_seconds))
    ctx = {"set": s, "intro": intro, "lang": lang, "event": event, "error": error, "attempt": attempt,
           "duration": int(s.quiz_duration), "count": sum(1 for c in chs if c.validation_type.value != "none"),
           "exam": events.is_exam(event), "questions": [], "review": [], "score": 0}
    if attempt is not None and attempt.state == QuizState.started:
        answers = attempt.answers or {}
        base = public_base(request, settings)
        for ch in chs:
            value = answers.get(ch.id)
            ctx["questions"].append({
                "id": ch.id, "title": play.tr(ch.title, lang), "points": ch.points, "kind": ch.validation_type.value,
                "statement": play.statement_html(settings.challs_dir, ch.path, lang, platform_url=base, user=user),
                "question": play.tr((ch.spec.get("validation") or {}).get("question"), lang),
                "choices": play.qcm_choices(ch, lang) if ch.validation_type.value == "qcm" else [],
                "multiple": play.qcm_multiple(ch) if ch.validation_type.value == "qcm" else False,
                "picked": set(value) if isinstance(value, list) else set(),
                "flag": value if isinstance(value, str) else "",
                "files": play.attached_files(ch),
            })
        ctx["deadline"] = as_utc(attempt.deadline_at).isoformat()
        ctx["server_now"] = utcnow().isoformat()
        ctx["remaining"] = int(quiz.remaining(attempt))
    elif attempt is not None and not ctx["exam"]:
        ctx["review"] = quiz.review(db, attempt, chs, lang)
        ctx["score"] = sum(r["points"] for r in ctx["review"] if r["correct"])
    return render(request, "quiz.html", status=status, user=user, **ctx)


@router.post("/sets/{set_id}/quiz/start")
def start(request: Request, set_id: str, user: User = Depends(require_user), db: Session = Depends(get_db)) -> Response:
    s, event, _ = _context(db, user, set_id)
    try:
        attempt = quiz.start(db, user, s, event)
    except quiz.QuizError as exc:
        return render(request, "message.html", status=exc.status, title="Questionnaire", message=exc.message)
    if attempt.state == QuizState.started:
        realtime.publish(db, request.app.state.hub, realtime.message(
            "sub", user_id=user.id, event_id=attempt.event_id, exam=events.is_exam(event)))
    return _back(s)


@router.post("/sets/{set_id}/quiz/save", response_model=None)
def save(request: Request, set_id: str, form: FormData = Depends(form_data), user: User = Depends(require_user),
         db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    s, event, chs = _context(db, user, set_id)
    attempt = quiz.current_attempt(db, user.id, s.id, event.id if event is not None else None)
    if attempt is None:
        raise HTTPException(404, "Introuvable")
    limiter, key = request.app.state.rate_limiter, f"quiz-save:{user.id}:{s.id}"
    if limiter.blocked(key, SAVE_LIMIT, SAVE_WINDOW):
        return JSONResponse({"saved": False, "error": "Trop de sauvegardes, patientez."}, status_code=429)
    limiter.hit(key, SAVE_WINDOW)
    try:
        attempt = quiz.save(db, attempt.id, user, _answers_from_form(chs, form), settings.quiz_grace_seconds)
    except quiz.QuizError as exc:
        if _wants_json(request):
            return JSONResponse({"saved": False, "error": exc.message}, status_code=exc.status)
        return _back(s)
    if _wants_json(request):
        return JSONResponse({"saved": True, "remaining": quiz.remaining(attempt), "at": utcnow().isoformat()})
    return _back(s)


@router.post("/sets/{set_id}/quiz/submit")
def submit(request: Request, set_id: str, form: FormData = Depends(form_data), user: User = Depends(require_user),
           db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    s, event, chs = _context(db, user, set_id)
    attempt = quiz.current_attempt(db, user.id, s.id, event.id if event is not None else None)
    if attempt is None:
        raise HTTPException(404, "Introuvable")
    try:
        done = quiz.submit(db, attempt.id, user, _answers_from_form(chs, form), grace=settings.quiz_grace_seconds,
                           secret=settings.secret_key.get_secret_value())
    except quiz.QuizError as exc:
        raise HTTPException(exc.status, exc.message) from None
    _signal(request, db, done)
    return _back(s)
