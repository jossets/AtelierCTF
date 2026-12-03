"""Pages en direct : tableau de bord enseignant et classement étudiant (docs/specs.md §8).

Chaque page charge un fragment HTML, puis ouvre un flux SSE qui ne transporte que des signaux « à recharger ».
Le fragment est rechargé par ``/static/live.js`` avec les droits de la session : le flux ne divulgue rien par lui-même.

Les flux sont des routes asynchrones qui **ne gardent pas** de session SQL ouverte : l'authentification est faite au
début, avec une session courte, puis revérifiée régulièrement.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from . import dashboard, events, notify, play, realtime
from .auth import _load_session, platform_open, require_teacher, require_user, safe_next
from .deps import OptInt, get_db
from .models import Event, Role, SchoolClass, User
from .routes_auth import render
from .routes_student import _parse_day

router = APIRouter()


# --------------------------------------------------------------------------- flux SSE générique

def _stream_user(request: Request, check: Callable[[Session, User], bool]) -> int | None:
    """Session valide et droits encore accordés ? (session SQL courte, thread de travail)"""
    with request.app.state.sessionmaker() as db:
        auth = _load_session(db, request, request.app.state.settings)
        if auth is None:
            return None
        user = auth[0]
        if user.role == Role.student and not platform_open(db):
            return None
        return user.id if check(db, user) else None


async def _sse(request: Request, check: Callable[[Session, User], bool], accept: realtime.Accept,
               coalesce: float) -> Response:
    settings = request.app.state.settings
    user_id = await run_in_threadpool(_stream_user, request, check)
    if user_id is None:
        return Response("accès refusé", status_code=403, media_type="text/plain; charset=utf-8")
    hub: realtime.Hub = request.app.state.hub
    sub = hub.subscribe(user_id, lambda m: m.get("k") == "reset" or accept(m))
    if sub is None:
        return Response("trop de flux ouverts", status_code=429, media_type="text/plain; charset=utf-8")

    async def gen():
        loop = asyncio.get_running_loop()
        start = loop.time()
        next_check = start + settings.sse_recheck_seconds
        try:
            yield "retry: 5000\n\n"
            while True:
                now = loop.time()
                if now - start >= settings.sse_max_seconds:
                    break  # le navigateur se reconnecte : droits revérifiés, connexions jamais éternelles
                if now >= next_check:
                    if await run_in_threadpool(_stream_user, request, check) is None:
                        yield "event: close\ndata: 1\n\n"
                        break
                    next_check = now + settings.sse_recheck_seconds
                timeout = max(0.05, min(settings.sse_heartbeat_seconds, next_check - now,
                                        start + settings.sse_max_seconds - now))
                try:
                    await asyncio.wait_for(sub.event.wait(), timeout)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if sub.closed:
                    break
                await asyncio.sleep(coalesce)  # regroupe les signaux arrivés entre-temps
                sub.event.clear()
                yield "event: update\ndata: 1\n\n"
        finally:
            hub.unsubscribe(sub)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# --------------------------------------------------------------------------- tableau de bord enseignant

def _scope(db: Session, event_id: int | None, class_id: int | None) -> dashboard.Scope:
    event = db.get(Event, event_id) if event_id is not None else None
    cls = db.get(SchoolClass, class_id) if class_id is not None else None
    if (event_id is not None and event is None) or (class_id is not None and cls is None):
        raise HTTPException(404, "Introuvable")
    return dashboard.Scope(event, cls)


def _query(event_id: int | None, class_id: int | None) -> str:
    parts = [f"event_id={event_id}" if event_id is not None else "", f"class_id={class_id}" if class_id is not None else ""]
    return "&".join(p for p in parts if p)


@router.get("/teacher/dashboard")
def dashboard_page(request: Request, event_id: OptInt = None, class_id: OptInt = None,
                   user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> Response:
    scope = _scope(db, event_id, class_id)
    all_events = list(db.scalars(select(Event).order_by(Event.starts_at.desc()).limit(100)))
    classes = list(db.scalars(select(SchoolClass).where(SchoolClass.archived_at.is_(None)).order_by(SchoolClass.name)))
    if scope.empty:
        running = [e for e in all_events if events.event_summary(db, e)["state"] == "running"]
        if running:  # par défaut : l'event en cours
            scope = dashboard.Scope(running[0], None)
            event_id = running[0].id
    q = _query(event_id, class_id)
    return render(request, "teacher_dashboard.html", user=user, events=all_events, classes=classes,
                  event_id=event_id, class_id=class_id, query=q,
                  data=None if scope.empty else dashboard.build(db, scope))


@router.get("/teacher/dashboard/fragment")
def dashboard_fragment(request: Request, event_id: OptInt = None, class_id: OptInt = None,
                       user: User = Depends(require_teacher), db: Session = Depends(get_db)) -> Response:
    scope = _scope(db, event_id, class_id)
    if scope.empty:
        raise HTTPException(404, "Introuvable")
    return render(request, "_dashboard.html", user=user, data=dashboard.build(db, scope))


@router.get("/teacher/dashboard/stream")
async def dashboard_stream(request: Request, event_id: OptInt = None, class_id: OptInt = None) -> Response:
    def check(db: Session, user: User) -> bool:
        return user.role == Role.teacher

    members = {"ids": frozenset()}  # lu par d'autres threads : on remplace l'ensemble, on ne le modifie pas

    def load(db: Session, user: User) -> bool:
        if not check(db, user):
            return False
        try:
            scope = _scope(db, event_id, class_id)
        except HTTPException:
            return False
        members["ids"] = frozenset(dashboard.member_ids(db, scope))  # rafraîchi à chaque revérification
        return not scope.empty

    def accept(m: dict) -> bool:
        if m.get("u") not in members["ids"]:
            return False
        if m.get("k") == "inst":
            return True
        return m.get("e") == event_id if event_id is not None else m.get("e") is None

    return await _sse(request, load, accept, request.app.state.settings.sse_coalesce_teacher)


# --------------------------------------------------------------------------- classement étudiant

def scoreboard_allowed(db: Session, user: User, event_id: int | None) -> bool:
    """Mêmes règles que la page /scoreboard : rien pendant un examen ; un event seulement s'il est consultable."""
    if user.role != Role.teacher and events.is_exam(events.active_event(db, user)):
        return False
    return event_id is None or event_id in {e.id for e in events.scoreboard_events(db, user)}


@router.get("/scoreboard/fragment")
def scoreboard_fragment(request: Request, class_id: OptInt = None, since: str | None = None,
                        until: str | None = None, event_id: OptInt = None, user: User = Depends(require_user),
                        db: Session = Depends(get_db)) -> Response:
    if not scoreboard_allowed(db, user, event_id):
        raise HTTPException(404, "Introuvable")
    rows = play.scoreboard(db, class_id=class_id, since=_parse_day(since), until=_parse_day(until, end=True),
                           event_id=event_id)
    return render(request, "_scoreboard_table.html", user=user, rows=rows, me=user.id)


@router.get("/scoreboard/stream")
async def scoreboard_stream(request: Request, event_id: OptInt = None) -> Response:
    def accept(m: dict) -> bool:
        # Jamais de signal venant d'un examen : il trahirait l'activité des candidats.
        return m.get("k") == "sub" and not m.get("x") and m.get("e") == event_id

    return await _sse(request, lambda db, user: scoreboard_allowed(db, user, event_id), accept,
                      request.app.state.settings.sse_coalesce_student)



# --------------------------------------------------------------------------- panneau de notifications (toutes les pages)

@router.get("/notify/fragment")
def notify_fragment(request: Request, back: str = "/", user: User = Depends(require_user),
                    db: Session = Depends(get_db)) -> Response:
    return render(request, "_notify.html", user=user, notices=notify.notices(db, user), back=safe_next(back))


@router.get("/notify/stream")
async def notify_stream(request: Request) -> Response:
    holder = {"uid": None}

    def check(db: Session, user: User) -> bool:
        holder["uid"] = user.id
        return True

    def accept(m: dict) -> bool:
        # Ses propres instances (expiration, arrêt) et les messages des enseignants (le fragment filtre les destinataires).
        return m.get("k") == "msg" or (m.get("k") == "inst" and m.get("u") == holder["uid"])

    return await _sse(request, check, accept, request.app.state.settings.sse_coalesce_notify)
