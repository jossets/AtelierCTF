"""Sessions, cookies, protection CSRF, limitation de débit et dépendances d'accès (docs/specs.md §3).

Modèle de menace propre à la plateforme : les challenges sont volontairement vulnérables (XSS…) et peuvent être servis
sur des sous-domaines du même site que la plateforme. D'où :
- cookies sans attribut Domain et, en HTTPS, préfixe ``__Host-`` (un sous-domaine ne peut ni les lire ni les écraser) ;
- SameSite ne suffit pas contre un sous-domaine (même « site ») : jeton CSRF + contrôle de l'en-tête Origin sur toute
  requête qui modifie quelque chose, connexion comprise.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.responses import Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import Settings
from .deps import get_db
from .models import PlatformSetting, Role, User, UserSession, utcnow
from .security import hash_token, new_token, tokens_equal

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LAST_SEEN_RESOLUTION = timedelta(minutes=5)  # limite les écritures en base : une mise à jour au plus toutes les 5 min
TOKEN_MAX_LEN = 100


# --------------------------------------------------------------------------- erreurs traitées par main.py

class LoginRequired(Exception):
    """Pas de session valide : redirection vers /login (pages) ou 401 (API)."""


class Forbidden(Exception):
    def __init__(self, message: str = "Accès refusé.") -> None:
        super().__init__(message)
        self.message = message


class CsrfError(Forbidden):
    def __init__(self) -> None:
        super().__init__("Requête refusée (jeton de sécurité absent ou invalide). Rechargez la page et recommencez.")


# --------------------------------------------------------------------------- utilitaires

def as_utc(dt: datetime) -> datetime:
    """SQLite rend des dates sans fuseau ; elles sont toujours écrites en UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def client_ip(request: Request) -> str:
    # Derrière Traefik, uvicorn doit être lancé avec --proxy-headers et --forwarded-allow-ips=<IP de Traefik>,
    # sinon tous les étudiants auraient l'IP du proxy (et partageraient la même limite de débit).
    return request.client.host if request.client else "?"


def session_cookie_name(settings: Settings) -> str:
    return "__Host-atelier_session" if settings.cookie_secure else "atelier_session"


def csrf_cookie_name(settings: Settings) -> str:
    return "__Host-atelier_csrf" if settings.cookie_secure else "atelier_csrf"


def safe_next(value: str | None) -> str:
    """Cible de redirection après connexion : chemin local uniquement (pas de redirection ouverte)."""
    if (not value or not value.startswith("/") or value.startswith("//") or "\\" in value
            or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value) or len(value) > 500):
        return "/"
    return value


# --------------------------------------------------------------------------- plateforme ouverte / fermée

PLATFORM_OPEN_KEY = "platform_open"


def platform_open(db: Session) -> bool:
    row = db.get(PlatformSetting, PLATFORM_OPEN_KEY)
    return True if row is None else bool(row.value)


def set_platform_open(db: Session, value: bool) -> None:
    row = db.get(PlatformSetting, PLATFORM_OPEN_KEY)
    if row is None:
        db.add(PlatformSetting(key=PLATFORM_OPEN_KEY, value=value))
    else:
        row.value = value


# --------------------------------------------------------------------------- sessions

def start_session(db: Session, user: User, request: Request, settings: Settings) -> str:
    """Crée une nouvelle session (jamais de réutilisation d'un jeton existant) et renvoie le jeton du cookie."""
    now = utcnow()
    token = new_token()
    db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at < now))
    db.add(UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        created_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
        last_seen_at=now,
        user_agent=(request.headers.get("user-agent") or "")[:300] or None,
        ip=client_ip(request)[:45],
    ))
    user.last_login_at = now
    return token


def revoke_sessions(db: Session, user_id: int, except_id: int | None = None) -> None:
    stmt = delete(UserSession).where(UserSession.user_id == user_id)
    if except_id is not None:
        stmt = stmt.where(UserSession.id != except_id)
    db.execute(stmt)


def purge_expired_sessions(db: Session) -> int:
    return db.execute(delete(UserSession).where(UserSession.expires_at < utcnow())).rowcount or 0


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        session_cookie_name(settings), token,
        max_age=settings.session_ttl_hours * 3600, path="/",
        httponly=True, secure=bool(settings.cookie_secure), samesite="lax",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(session_cookie_name(settings), path="/", httponly=True,
                           secure=bool(settings.cookie_secure), samesite="lax")


def _load_session(db: Session, request: Request, settings: Settings) -> tuple[User, UserSession] | None:
    token = request.cookies.get(session_cookie_name(settings))
    if not token or len(token) > TOKEN_MAX_LEN:
        return None
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if sess is None:
        return None
    now = utcnow()
    last_seen = as_utc(sess.last_seen_at)
    if as_utc(sess.expires_at) <= now or last_seen + timedelta(hours=settings.session_idle_hours) <= now:
        db.delete(sess)
        db.commit()
        return None
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active or user.anonymized_at is not None or user.password_hash is None:
        return None
    if now - last_seen >= LAST_SEEN_RESOLUTION:
        sess.last_seen_at = now
        db.commit()
    return user, sess


# --------------------------------------------------------------------------- dépendances d'accès

def current_session(request: Request, db: Session = Depends(get_db)) -> tuple[User, UserSession] | None:
    if not hasattr(request.state, "auth"):
        request.state.auth = _load_session(db, request, request.app.state.settings)
        request.state.user = request.state.auth[0] if request.state.auth else None
    return request.state.auth


def current_user(auth: tuple[User, UserSession] | None = Depends(current_session)) -> User | None:
    return auth[0] if auth else None


def require_user(request: Request, user: User | None = Depends(current_user), db: Session = Depends(get_db)) -> User:
    if user is None:
        raise LoginRequired()
    if user.role == Role.student and not platform_open(db):
        raise Forbidden("La plateforme est fermée pour le moment.")
    return user


def require_teacher(user: User = Depends(require_user)) -> User:
    if user.role != Role.teacher:
        raise Forbidden("Réservé aux enseignants.")
    return user


# --------------------------------------------------------------------------- CSRF (double soumission + Origin)

def csrf_token(request: Request) -> str:
    """Jeton à placer dans les formulaires (champ ``csrf_token``) ou l'en-tête ``X-CSRF-Token`` (htmx)."""
    tok = getattr(request.state, "csrf_token", None)
    if tok:
        return tok
    tok = request.cookies.get(csrf_cookie_name(request.app.state.settings))
    if not tok or len(tok) > TOKEN_MAX_LEN or len(tok) < 32:
        tok = new_token()
        request.state.csrf_new = True  # le middleware de main.py pose le cookie
    request.state.csrf_token = tok
    return tok


def set_csrf_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(csrf_cookie_name(settings), token, path="/", httponly=True,
                        secure=bool(settings.cookie_secure), samesite="lax")


def expected_origin(request: Request, settings: Settings) -> str:
    if settings.public_url:
        parts = urlsplit(settings.public_url)
        return f"{parts.scheme}://{parts.netloc}"
    return f"{request.url.scheme}://{request.url.netloc}"


async def csrf_protect(request: Request) -> None:
    """Dépendance globale de l'application : toute méthode non sûre doit porter le jeton CSRF."""
    if request.method in SAFE_METHODS:
        return
    if request.url.path == "/_forward_auth":
        # Appelée par Traefik avec la méthode de la requête d'origine ; elle ne modifie rien et ne répond que oui/non
        # au vu du cookie de l'instance.
        return
    settings: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    if origin is not None and origin != expected_origin(request, settings):
        raise CsrfError()
    sent = request.headers.get("x-csrf-token")
    if sent is None and request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        # Les envois multipart (fichiers) doivent passer le jeton en en-tête : pas de lecture du corps avant contrôle.
        sent = (await request.form()).get("csrf_token")
    elif sent is None and request.headers.get("content-type", "").startswith("multipart/form-data"):
        # Envoi de fichier depuis un formulaire HTML : le jeton est dans l'URL (``action="...?csrf_token=..."``), ce qui
        # évite de lire le corps avant le contrôle. L'en-tête Origin a déjà été vérifié ci-dessus.
        sent = request.query_params.get("csrf_token")
    cookie = request.cookies.get(csrf_cookie_name(settings))
    if not cookie or not isinstance(sent, str) or not tokens_equal(cookie, sent):
        raise CsrfError()


# --------------------------------------------------------------------------- limitation de débit (en mémoire)

class RateLimiter:
    """Fenêtre glissante en mémoire. Suffit tant qu'il n'y a qu'une instance du service web (docs/specs.md §10)."""

    def __init__(self, max_keys: int = 100_000) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def _window(self, key: str, window_s: float, now: float) -> deque[float]:
        q = self._hits.setdefault(key, deque())
        while q and q[0] <= now - window_s:
            q.popleft()
        return q

    def blocked(self, key: str, limit: int, window_s: float) -> bool:
        with self._lock:
            return len(self._window(key, window_s, time.monotonic())) >= limit

    def hit(self, key: str, window_s: float) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) >= self._max_keys:
                self._prune(now, window_s)
            self._window(key, window_s, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _prune(self, now: float, window_s: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - window_s]:
            del self._hits[k]
        if len(self._hits) >= self._max_keys:  # attaque par saturation : on repart de zéro plutôt que d'exploser
            self._hits.clear()
