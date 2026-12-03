"""Accès aux instances web via Traefik (docs/specs.md §6.3).

Les applications des challenges sont volontairement vulnérables : elles ne doivent jamais recevoir le cookie de session de
la plateforme (il reste limité à l'hôte de la plateforme). L'accès à une instance passe par :

1. ``GET /instances/{id}/open/{service}`` (plateforme, session requise) : vérifie que l'utilisateur est le propriétaire ou
   un enseignant, puis redirige vers ``<hôte du lab>/_atelier_auth?t=<ticket>``. Le ticket est signé, valable 60 s,
   à usage unique.
2. ``GET /_atelier_auth`` (servi sur l'hôte du lab, routé par Traefik vers le serveur web) : échange le ticket contre un
   cookie signé, HttpOnly, propre à **une** instance (chemin ``/i/<id>/`` en mode path, hôte dédié en mode fqdn).
3. ``/_forward_auth`` (ForwardAuth Traefik, à chaque requête vers une instance) : vérifie ce cookie, puis que l'instance
   est toujours active et que l'utilisateur y a encore droit.

Isolation : seul le mode fqdn (une origine par instance) isole vraiment les instances entre elles dans le navigateur.
En mode path, toutes les instances partagent une origine : le JavaScript d'une instance peut lire les autres instances
pour lesquelles le navigateur détient un cookie. On y bloque au moins les service workers (qui survivraient à l'onglet et
intercepteraient les tickets suivants) ; le reste du risque est documenté (docs/specs.md §6.3).
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from .instances import is_active
from .models import Instance, Role, User
from .security import sign, unsign

TICKET_TTL = 60
COOKIE_MAX_TTL = 48 * 3600
CACHE_TTL = 10.0  # une page de lab charge des dizaines de ressources : on évite une requête SQL par ressource

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_PATH_RE = re.compile(rf"^/i/({_UUID})/([a-z0-9-]{{1,20}})(/|$)")
_HOST_RE = re.compile(rf"^({_UUID})-([a-z0-9-]{{1,20}})\.")


def cookie_name(instance_id: str, secure: bool, host_only: bool = False) -> str:
    """En HTTPS, ``__Host-`` pour une instance qui a son propre nom d'hôte (cookie impossible à poser depuis un autre
    sous-domaine), ``__Secure-`` en mode path (chemin limité, donc pas de ``__Host-``)."""
    prefix = ("__Host-" if host_only else "__Secure-") if secure else ""
    return f"{prefix}atelier_i_{instance_id.replace('-', '')}"


def target_from_forwarded(host: str, uri: str) -> tuple[str, str, str] | None:
    """(instance, service, mode) visés, d'après l'URL d'origine transmise par Traefik.

    Le nom d'hôte prime : en mode fqdn, Traefik route sur l'hôte seul. Lire le chemin d'abord permettrait de présenter
    le cookie de son instance A dans ``/i/<A>/…`` tout en visant l'hôte de l'instance B.
    """
    if m := _HOST_RE.match(host.lower()):
        return m.group(1), m.group(2), "fqdn"
    path = uri.split("?", 1)[0]
    if m := _PATH_RE.match(path):
        return m.group(1), m.group(2), "path"
    return None


def can_access(user: User | None, inst: Instance | None) -> bool:
    if user is None or inst is None or not user.is_active or user.anonymized_at is not None:
        return False
    return is_active(inst) and (inst.user_id == user.id or user.role == Role.teacher)


class NonceStore:
    """Tickets déjà utilisés (une seule instance du serveur web, docs/specs.md §10)."""

    def __init__(self) -> None:
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def use(self, nonce: str, expires: float) -> bool:
        now = time.time()
        with self._lock:
            if len(self._seen) > 10_000:
                self._seen = {k: v for k, v in self._seen.items() if v > now}
            if nonce in self._seen:
                return False
            self._seen[nonce] = expires
            return True


class AccessCache:
    def __init__(self) -> None:
        self._ok: dict[str, float] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        with self._lock:
            exp = self._ok.get(key)
            return exp is not None and exp > time.monotonic()

    def put(self, key: str) -> None:
        with self._lock:
            if len(self._ok) > 50_000:
                self._ok.clear()
            self._ok[key] = time.monotonic() + CACHE_TTL


def make_ticket(secret: str, inst: Instance, user: User, service: str) -> str:
    return sign(secret, "instance-ticket",
                {"i": inst.id, "u": user.id, "s": service, "n": secrets.token_urlsafe(12)}, TICKET_TTL)


def lab_origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def redeem_ticket(db: Session, secret: str, nonces: NonceStore, ticket: str | None):
    """Renvoie (instance, utilisateur, service, url) si le ticket est valide et utilisable, sinon None."""
    data = unsign(secret, "instance-ticket", ticket)
    if data is None or not isinstance(data.get("n"), str):
        return None
    inst = db.get(Instance, str(data.get("i")))
    user = db.get(User, data.get("u")) if isinstance(data.get("u"), int) else None
    if not can_access(user, inst):
        return None
    service = str(data.get("s"))
    url = ((inst.info or {}).get("services", {}).get(service) or {}).get("url")
    if not url:
        return None
    if not nonces.use(data["n"], data["e"]):
        return None
    return inst, user, service, url


def make_cookie_value(secret: str, inst: Instance, user: User, ttl: int) -> str:
    return sign(secret, "instance-cookie", {"i": inst.id, "u": user.id}, min(ttl, COOKIE_MAX_TTL))


def check_cookie(db: Session, secret: str, cache: AccessCache, instance_id: str, value: str | None) -> bool:
    data = unsign(secret, "instance-cookie", value)
    if data is None or data.get("i") != instance_id:
        return False
    if value and cache.hit(value):
        return True
    inst = db.get(Instance, instance_id)
    user = db.get(User, data.get("u")) if isinstance(data.get("u"), int) else None
    if not can_access(user, inst):
        return False
    cache.put(value)
    return True
