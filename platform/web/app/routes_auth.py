"""Pages : connexion, inscription, activation / réinitialisation, compte."""
from __future__ import annotations

import hashlib
import logging
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import accounts, notify
from .auth import (
    clear_session_cookie,
    client_ip,
    csrf_token,
    current_session,
    current_user,
    platform_open,
    require_user,
    safe_next,
    set_session_cookie,
    start_session,
)
from .config import Settings
from .deps import get_app_settings, get_db
from .models import Role, TokenPurpose, User, UserSession
from .security import PASSWORD_MAX, needs_rehash, hash_password, verify_password

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
STATIC_DIR = Path(__file__).parent / "static"


@lru_cache(maxsize=64)
def _static_version(name: str) -> str:
    try:
        return hashlib.sha256((STATIC_DIR / name).read_bytes()).hexdigest()[:10]
    except OSError:
        return "0"


def static_url(name: str) -> str:
    """URL d'un fichier statique avec l'empreinte de son contenu : une nouvelle version n'est jamais servie depuis le
    cache du navigateur (les fichiers ne changent qu'avec l'image, d'où le cache en mémoire)."""
    return f"/static/{name}?v={_static_version(name)}"


templates.env.globals["static"] = static_url
log = logging.getLogger("atelier.web")
router = APIRouter()

LOGIN_ERROR = "E-mail ou mot de passe incorrect."


def render(request: Request, template: str, /, status: int = 200, **ctx) -> Response:
    ctx.setdefault("user", getattr(request.state, "user", None))
    if ctx["user"] is not None and not template.startswith("_") and "frame" not in ctx:
        ctx["frame"] = _frame(request, ctx["user"], ctx.get("event"))
    return templates.TemplateResponse(request, template, {"csrf_token": csrf_token(request), **ctx},
                                      status_code=status)


def _frame(request: Request, user: User, event) -> dict | None:
    """Index et notifications de base.html, avec la session SQL de la requête. Une erreur ne casse pas la page."""
    db = getattr(request.state, "db", None)
    if db is None:
        return None
    try:
        return {**notify.frame(db, user, event), "agent": request.app.state.agent is not None}
    except Exception:  # noqa: BLE001
        log.exception("cadre de page en échec")
        db.rollback()
        return None


def public_base(request: Request, settings: Settings) -> str:
    """Base des liens envoyés : ATELIER_PUBLIC_URL (obligatoire en prod), l'en-tête Host seulement en dev."""
    return settings.public_url or str(request.base_url).rstrip("/")


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# --------------------------------------------------------------------------- connexion

@router.get("/login")
def login_form(request: Request, next: str = "/", user: User | None = Depends(current_user)) -> Response:
    if user is not None:
        return _redirect(safe_next(next))
    return render(request, "login.html", next=safe_next(next), email="")


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/"),
          db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    limiter = request.app.state.rate_limiter
    norm = (email or "").strip().lower()[:254]
    ip = client_ip(request)
    window = settings.login_window_minutes * 60
    key_pair, key_ip = f"login:{ip}:{norm}", f"login-ip:{ip}"
    if limiter.blocked(key_pair, settings.login_max_attempts, window) or \
            limiter.blocked(key_ip, settings.login_max_per_ip, window):
        return render(request, "login.html", status=429, next=safe_next(next), email=norm,
                      error="Trop de tentatives. Réessayez dans quelques minutes.")

    user = db.scalar(select(User).where(User.email == norm)) if norm else None
    # Toujours une vérification argon2, même sans compte : même durée de réponse dans les deux cas.
    ok = verify_password(user.password_hash if user else None, password[:PASSWORD_MAX + 1])
    if not ok or user is None or not user.is_active or user.anonymized_at is not None:
        limiter.hit(key_pair, window)
        limiter.hit(key_ip, window)
        return render(request, "login.html", status=400, next=safe_next(next), email=norm, error=LOGIN_ERROR)
    limiter.reset(key_pair)

    if user.role == Role.student and not platform_open(db):
        return render(request, "login.html", status=403, next=safe_next(next), email=norm,
                      error="La plateforme est fermée pour le moment.")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    token = start_session(db, user, request, settings)
    db.commit()
    response = _redirect(safe_next(next))
    set_session_cookie(response, token, settings)
    return response


@router.post("/logout")
def logout(auth: tuple[User, UserSession] | None = Depends(current_session), db: Session = Depends(get_db),
           settings: Settings = Depends(get_app_settings)) -> Response:
    if auth is not None:
        db.delete(auth[1])
        db.commit()
    response = _redirect("/login")
    clear_session_cookie(response, settings)
    return response


# --------------------------------------------------------------------------- inscription avec code de classe

@router.get("/register")
def register_form(request: Request, code: str = "", db: Session = Depends(get_db)) -> Response:
    return render(request, "register.html", code=code[:32], name="", email="", closed=not platform_open(db))


@router.post("/register")
def register(request: Request, name: str = Form(""), email: str = Form(""), password: str = Form(""),
             password2: str = Form(""), code: str = Form(""),
             db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    ctx = {"code": code[:32], "name": name[:200], "email": email[:254], "closed": False}
    if not platform_open(db):
        return render(request, "register.html", status=403, **{**ctx, "closed": True})
    limiter = request.app.state.rate_limiter
    key = f"register:{client_ip(request)}"
    window = settings.login_window_minutes * 60
    if limiter.blocked(key, settings.register_max_per_ip, window):
        return render(request, "register.html", status=429, error="Trop d'inscriptions depuis cette adresse. "
                      "Réessayez dans quelques minutes.", **ctx)
    limiter.hit(key, window)
    if password != password2:
        return render(request, "register.html", status=400, error="Les deux mots de passe diffèrent.", **ctx)
    try:
        user = accounts.register_student(db, name=name, email=email, password=password, join_code=code)
        token = start_session(db, user, request, settings)
        db.commit()
    except accounts.AccountError as exc:
        db.rollback()
        return render(request, "register.html", status=400, error=str(exc), **ctx)
    response = _redirect("/")
    set_session_cookie(response, token, settings)
    return response


# --------------------------------------------------------------------------- liens d'activation / réinitialisation

@router.get("/activate/{token}")
def activate_form(request: Request, token: str, db: Session = Depends(get_db)) -> Response:
    found = accounts.lookup_link(db, token)
    if found is None:
        return render(request, "message.html", status=404, title="Lien invalide",
                      message="Ce lien est invalide, a expiré ou a déjà servi. "
                              "Demandez-en un nouveau à votre enseignant.")
    row, user = found
    return render(request, "activate.html", token=token, target=user,
                  reset=row.purpose == TokenPurpose.reset)


@router.post("/activate/{token}")
def activate(request: Request, token: str, password: str = Form(""), password2: str = Form(""),
             db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    found = accounts.lookup_link(db, token)
    if found is None:
        return render(request, "message.html", status=404, title="Lien invalide",
                      message="Ce lien est invalide, a expiré ou a déjà servi.")
    row, target = found
    reset = row.purpose == TokenPurpose.reset
    if password != password2:
        return render(request, "activate.html", status=400, token=token, target=target, reset=reset,
                      error="Les deux mots de passe diffèrent.")
    try:
        user = accounts.use_link(db, token, password)
    except accounts.AccountError as exc:
        db.rollback()
        return render(request, "activate.html", status=400, token=token, target=target, reset=reset, error=str(exc))
    if user.role == Role.student and not platform_open(db):
        db.commit()
        return render(request, "message.html", title="Mot de passe enregistré",
                      message="Votre mot de passe est enregistré. La plateforme est fermée pour le moment : "
                              "vous pourrez vous connecter à son ouverture.")
    session_token = start_session(db, user, request, settings)
    db.commit()
    response = _redirect("/")
    set_session_cookie(response, session_token, settings)
    return response


# --------------------------------------------------------------------------- compte

@router.get("/account")
def account(request: Request, user: User = Depends(require_user)) -> Response:
    return render(request, "account.html", user=user)


@router.post("/account/password")
def account_password(request: Request, current: str = Form(""), password: str = Form(""),
                     password2: str = Form(""), user: User = Depends(require_user),
                     auth: tuple[User, UserSession] = Depends(current_session),
                     db: Session = Depends(get_db)) -> Response:
    if password != password2:
        return render(request, "account.html", status=400, user=user, error="Les deux mots de passe diffèrent.")
    try:
        accounts.change_password(db, user, current, password, keep_session_id=auth[1].id)
        db.commit()
    except accounts.AccountError as exc:
        db.rollback()
        return render(request, "account.html", status=400, user=user, error=str(exc))
    return render(request, "account.html", user=user,
                  info="Mot de passe modifié. Vos autres sessions ont été déconnectées.")
