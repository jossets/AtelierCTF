"""Routes des instances : lancer, prolonger, arrêter, ouvrir ; ticket et ForwardAuth pour Traefik."""
from __future__ import annotations

from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from . import events, realtime
from . import instance_access as access
from . import instances as svc
from . import play
from .auth import as_utc, require_user, safe_next
from .config import Settings
from .deps import get_app_settings, get_db
from .models import Instance, InstanceKind, User, utcnow
from .routes_auth import public_base, render

router = APIRouter()

FORWARD_AUTH_PATH = "/_forward_auth"


def _signal(request: Request, db: Session, user_id: int) -> None:
    """Tableau de bord enseignant : instances actives (docs/specs.md §8)."""
    db.rollback()  # une erreur d'agent a pu laisser la transaction dans un état quelconque
    realtime.publish(db, request.app.state.hub, realtime.message("inst", user_id=user_id))


def _agent(request: Request):
    agent = request.app.state.agent
    if agent is None:
        raise svc.InstanceError("Les instances ne sont pas activées sur cette plateforme.", 503)
    return agent


def _back(next_url: str | None, default: str) -> RedirectResponse:
    return RedirectResponse(safe_next(next_url) if next_url else default, status_code=303)


def _error_page(request: Request, exc: svc.InstanceError) -> Response:
    return render(request, "message.html", status=exc.status, title="Instance", message=exc.message)


@router.get("/instances")
def my_instances(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db),
                 settings: Settings = Depends(get_app_settings)) -> Response:
    rows = svc.active_instances(db, user.id)
    return render(request, "instances.html", user=user, rows=rows, enabled=request.app.state.agent is not None,
                  xterm=next((i for i in rows if i.kind == InstanceKind.xterm), None),
                  boxes=[i for i in rows if i.kind == InstanceKind.box], max_boxes=settings.max_box_instances)


@router.post("/c/{challenge_id}/instance")
def start_box(request: Request, challenge_id: str, next: str = Form(""), user: User = Depends(require_user),
              db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    ch = play.get_visible_challenge(db, challenge_id, events.active_event(db, user))
    if ch is None:
        return render(request, "message.html", status=404, title="Introuvable", message="Challenge introuvable.")
    try:
        svc.start_box(db, _agent(request), settings, user, ch)
    except svc.InstanceError as exc:
        return _error_page(request, exc)
    finally:
        _signal(request, db, user.id)
    return _back(next, f"/c/{quote(ch.id)}")


@router.post("/xterm")
def start_xterm(request: Request, next: str = Form(""), user: User = Depends(require_user),
                db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        svc.start_xterm(db, _agent(request), settings, user)
    except svc.InstanceError as exc:
        return _error_page(request, exc)
    finally:
        _signal(request, db, user.id)
    return _back(next, "/instances")


@router.post("/instances/{instance_id}/extend")
def extend(request: Request, instance_id: str, next: str = Form(""), user: User = Depends(require_user),
           db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        svc.extend(db, _agent(request), settings, svc.owned_active(db, user, instance_id))
    except svc.InstanceError as exc:
        return _error_page(request, exc)
    return _back(next, "/instances")


@router.post("/instances/{instance_id}/stop")
def stop(request: Request, instance_id: str, next: str = Form(""), user: User = Depends(require_user),
         db: Session = Depends(get_db)) -> Response:
    try:
        inst = svc.owned_active(db, user, instance_id)
        svc.stop(db, _agent(request), inst)
    except svc.InstanceError as exc:
        return _error_page(request, exc)
    _signal(request, db, inst.user_id)
    return _back(next, "/instances")


@router.get("/instances/{instance_id}/open/{service}")
def open_instance(request: Request, instance_id: str, service: str, user: User = Depends(require_user),
                  db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    inst = db.get(Instance, instance_id)
    if not access.can_access(user, inst):
        return render(request, "message.html", status=404, title="Instance",
                      message="Instance introuvable, arrêtée ou expirée. Relancez-la depuis la page du challenge.")
    url = ((inst.info or {}).get("services", {}).get(service) or {}).get("url")
    if not url:
        return render(request, "message.html", status=404, title="Instance", message="Ce service n'a pas d'accès web.")
    ticket = access.make_ticket(settings.secret_key.get_secret_value(), inst, user, service)
    return RedirectResponse(f"{access.lab_origin(url)}/_atelier_auth?t={quote(ticket)}", status_code=303)


@router.get("/_atelier_auth")
def atelier_auth(request: Request, t: str = "", db: Session = Depends(get_db),
                 settings: Settings = Depends(get_app_settings)) -> Response:
    """Servie sur l'hôte du lab (Traefik) : échange le ticket contre le cookie de l'instance."""
    secret = settings.secret_key.get_secret_value()
    found = access.redeem_ticket(db, secret, request.app.state.ticket_nonces, t)
    if found is None:
        return Response("Lien d'accès invalide ou expiré : rouvrez l'instance depuis la plateforme.",
                        status_code=403, media_type="text/plain; charset=utf-8")
    inst, user, service, url = found
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    ttl = max(60, int((as_utc(inst.expires_at) - utcnow()).total_seconds()) + 3600)  # survit à une prolongation
    path_mode = parts.path.startswith(f"/i/{inst.id}/")
    response = RedirectResponse(parts.path or "/", status_code=303)
    response.set_cookie(access.cookie_name(inst.id, secure, host_only=not path_mode),
                        access.make_cookie_value(secret, inst, user, ttl),
                        max_age=min(ttl, access.COOKIE_MAX_TTL), path=f"/i/{inst.id}/" if path_mode else "/",
                        httponly=True, secure=secure, samesite="lax")
    return response


@router.api_route(FORWARD_AUTH_PATH, methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                  include_in_schema=False)
def forward_auth(request: Request, db: Session = Depends(get_db),
                 settings: Settings = Depends(get_app_settings)) -> Response:
    """ForwardAuth Traefik : 204 si le cookie de l'instance est valide, sinon redirection vers la plateforme."""
    host = request.headers.get("x-forwarded-host", "")
    uri = request.headers.get("x-forwarded-uri", "/")
    target = access.target_from_forwarded(host, uri)
    if target is None:
        return Response(status_code=403)
    iid, service, mode = target
    if mode == "path" and request.headers.get("service-worker", "").lower() == "script":
        # Mode path : origine partagée. Un service worker enregistré par une instance pourrait intercepter les requêtes
        # vers toutes les autres (et les tickets d'accès) dans le navigateur d'un enseignant.
        return Response(status_code=403)
    secure = request.headers.get("x-forwarded-proto", "http") == "https"
    value = request.cookies.get(access.cookie_name(iid, secure, host_only=mode == "fqdn"))
    if access.check_cookie(db, settings.secret_key.get_secret_value(), request.app.state.access_cache, iid, value):
        return Response(status_code=204)
    method = request.headers.get("x-forwarded-method", "GET")
    if method in ("GET", "HEAD"):
        return RedirectResponse(f"{public_base(request, settings)}/instances/{iid}/open/{service}", status_code=302)
    return Response(status_code=401)
