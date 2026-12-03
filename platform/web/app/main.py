from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.orm import Session

import logging
import threading

from . import instances as inst_svc
from . import quiz, realtime, routes_auth, routes_editor, routes_instances, routes_live, routes_quiz, routes_student, routes_teacher, routes_teacher_ui
from .agent_client import AgentError, HttpAgent
from .instance_access import AccessCache, NonceStore
from .auth import (
    Forbidden,
    LoginRequired,
    RateLimiter,
    csrf_protect,
    require_user,
    set_csrf_cookie,
)
from .config import Settings, get_settings
from .db import make_engine, make_sessionmaker
from .deps import get_db
from .mailer import make_mailer
from .models import Challenge, User

MAX_BODY_BYTES = 2_000_000  # le plus gros envoi légitime est l'import CSV (1 Mo)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # same-origin : aucun Referer vers un autre site (les liens d'activation ne fuient pas, les instances sont d'autres
    # origines) ; surtout PAS no-referrer, qui fait envoyer « Origin: null » à chaque POST de formulaire (spec Fetch)
    # et ferait refuser tous les formulaires par le contrôle Origin de csrf_protect.
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
}


class BodyTooLarge(Exception):
    pass


class BodySizeLimit:
    """Refuse les corps de requête trop gros avant qu'ils ne soient lus en mémoire ou sur disque."""

    def __init__(self, app, max_bytes: int) -> None:
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        for name, value in scope.get("headers", []):
            if name == b"content-length" and value.isdigit() and int(value) > self.max_bytes:
                return await _send_413(send)
        received = 0
        started = False

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise BodyTooLarge()
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except BodyTooLarge:
            if not started:
                await _send_413(send)


async def _send_413(send) -> None:
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
    await send({"type": "http.response.body", "body": "Requête trop volumineuse.".encode()})


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api/") or "application/json" in request.headers.get("accept", "")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(settings.database_url)
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        listener = None
        if engine.dialect.name == "postgresql":
            listener = realtime.PgListener(settings.database_url, app.state.hub)
            listener.start()
        stop = threading.Event()
        thread = None
        if app.state.agent is not None and settings.instance_sweep_interval > 0:
            def loop() -> None:
                while not stop.is_set():
                    try:
                        with app.state.sessionmaker() as db:
                            inst_svc.ensure_host(db, settings)
                            db.commit()
                            result = inst_svc.sweep(db, app.state.agent)
                            for uid in result.get("users", []):
                                realtime.publish(db, app.state.hub, realtime.message("inst", user_id=uid))
                    except AgentError as exc:
                        logging.getLogger("atelier.instances").warning("agent injoignable : %s", exc.message)
                    except Exception:  # noqa: BLE001 - la boucle ne doit pas mourir
                        logging.getLogger("atelier.instances").exception("échec du balayage des instances")
                    stop.wait(settings.instance_sweep_interval)
            thread = threading.Thread(target=loop, name="instance-sweep", daemon=True)
            thread.start()
        quiz_thread = None
        if settings.quiz_sweep_interval > 0:
            def quiz_loop() -> None:
                secret = settings.secret_key.get_secret_value()
                while not stop.wait(settings.quiz_sweep_interval):
                    try:
                        with app.state.sessionmaker() as db:
                            for done in quiz.sweep(db, secret=secret, grace=settings.quiz_grace_seconds):
                                realtime.publish(db, app.state.hub, realtime.message(
                                    "sub", user_id=done.user_id, event_id=done.event_id, exam=done.exam))
                    except Exception:  # noqa: BLE001 - la boucle ne doit pas mourir
                        logging.getLogger("atelier.quiz").exception("échec de la validation automatique")
            quiz_thread = threading.Thread(target=quiz_loop, name="quiz-sweep", daemon=True)
            quiz_thread.start()
        yield
        app.state.hub.close_all()  # les flux SSE se terminent : l'arrêt du serveur n'attend pas
        if listener is not None:
            listener.stop()
        stop.set()
        for t in (thread, quiz_thread):
            if t:
                t.join(timeout=5)
        if isinstance(app.state.agent, HttpAgent):
            app.state.agent.close()
        engine.dispose()

    # csrf_protect s'applique à toutes les routes : impossible d'oublier une route qui modifie quelque chose.
    app = FastAPI(title="AtelierCTF", lifespan=lifespan, dependencies=[Depends(csrf_protect)],
                  docs_url="/api/docs" if settings.environment == "dev" else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if settings.environment == "dev" else None)
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter()
    app.state.mailer = make_mailer(settings)
    app.state.agent = (HttpAgent(settings.agent_url, settings.agent_token.get_secret_value())
                       if settings.agent_url and settings.agent_token else None)
    app.state.ticket_nonces = NonceStore()
    app.state.access_cache = AccessCache()
    app.state.hub = realtime.Hub(max_total=settings.sse_max_total, max_per_user=settings.sse_max_per_user)

    @app.middleware("http")
    async def headers_and_csrf_cookie(request: Request, call_next):
        response = await call_next(request)
        if getattr(request.state, "csrf_new", False):
            set_csrf_cookie(response, request.state.csrf_token, settings)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if not request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        elif "v" in request.query_params and response.status_code == 200:
            # URL versionnée par l'empreinte du fichier (routes_auth.static_url) : le contenu ne changera jamais.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers.setdefault("Cache-Control", "no-cache")  # revalidé à chaque fois (ETag)
        return response

    app.add_middleware(BodySizeLimit, max_bytes=MAX_BODY_BYTES)

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired) -> Response:
        if _wants_json(request):
            return JSONResponse({"detail": "authentification requise"}, status_code=401)
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)

    @app.exception_handler(Forbidden)
    async def _forbidden(request: Request, exc: Forbidden) -> Response:
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=403)
        return routes_auth.render(request, "message.html", status=403, title="Accès refusé", message=exc.message)

    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.include_router(routes_auth.router)
    app.include_router(routes_student.router)
    app.include_router(routes_instances.router)
    app.include_router(routes_teacher.router)
    app.include_router(routes_teacher_ui.router)
    app.include_router(routes_editor.router)
    app.include_router(routes_live.router)
    app.include_router(routes_quiz.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz(db: Session = Depends(get_db)) -> dict:
        try:
            db.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=503, detail="base de données indisponible") from exc
        return {"status": "ok"}

    @app.get("/api/me")
    def me(user: User = Depends(require_user)) -> dict:
        return {"id": user.id, "name": user.name, "email": user.email, "role": user.role.value, "locale": user.locale}

    # Liste provisoire (champs publics uniquement), en attendant les pages étudiant.
    @app.get("/api/challenges")
    def list_challenges(db: Session = Depends(get_db), user: User = Depends(require_user)) -> list[dict]:
        rows = db.scalars(
            select(Challenge).where(Challenge.active.is_(True)).order_by(Challenge.set_id, Challenge.position)
        )
        return [
            {"id": c.id, "set": c.set_id, "title": c.title, "category": c.category,
             "points": c.points, "type": c.validation_type.value}
            for c in rows
        ]

    return app


def app_factory() -> FastAPI:
    """Point d'entrée uvicorn : ``uvicorn app.main:app_factory --factory``."""
    return create_app()
