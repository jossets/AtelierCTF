"""Primitives : hachage des mots de passe, jetons aléatoires, codes de classe."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# Paramètres OWASP pour argon2id (m=19 Mio, t=2, p=1) : assez lent pour un attaquant, assez léger pour
# encaisser ~800 connexions au démarrage d'un CTF sans saturer la mémoire du serveur.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)

PASSWORD_MIN = 8
PASSWORD_MAX = 128  # borne haute : évite de hacher des méga-octets

# Haché réel d'un mot de passe aléatoire : on le vérifie quand l'e-mail est inconnu pour que la réponse prenne
# le même temps qu'avec un compte existant (pas de découverte des comptes par chronométrage).
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def password_problem(password: str, email: str | None = None) -> str | None:
    """Message d'erreur (en français) si le mot de passe est refusé, sinon None."""
    if len(password) < PASSWORD_MIN:
        return f"Le mot de passe doit faire au moins {PASSWORD_MIN} caractères."
    if len(password) > PASSWORD_MAX:
        return f"Le mot de passe doit faire au plus {PASSWORD_MAX} caractères."
    if email and password.strip().lower() == email.strip().lower():
        return "Le mot de passe ne doit pas être votre adresse e-mail."
    return None


def new_token() -> str:
    """Jeton opaque de 256 bits, utilisable dans une URL ou un cookie."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Seul ce hachage est stocké : une fuite de la base ne donne ni sessions ni liens utilisables."""
    return hashlib.sha256(token.encode()).hexdigest()


def tokens_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


# Code de classe lisible au tableau : pas de caractères ambigus (0/O, 1/I/L).
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_join_code(length: int = 8) -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))


# --------------------------------------------------------------------------- dérivation de clés, jetons signés

def derive_key(secret: str, purpose: str) -> bytes:
    """Une clé par usage : un jeton fabriqué pour un usage n'est jamais accepté pour un autre."""
    return hmac.new(secret.encode(), f"atelier:{purpose}".encode(), hashlib.sha256).digest()


def dynamic_flag(secret: str, user_id: int, challenge_id: str, prefix: str) -> str:
    """Flag personnel (docs/specs.md §7) : préfixe + HMAC-SHA256(secret, user_id + challenge_id)[:16]."""
    mac = hmac.new(derive_key(secret, "dynamic-flag"), f"{user_id}:{challenge_id}".encode(), hashlib.sha256)
    return f"{prefix}{mac.hexdigest()[:16]}"


def sign(secret: str, purpose: str, payload: dict, ttl_seconds: int) -> str:
    """Jeton compact ``données.signature`` (base64url), avec expiration ``e`` (epoch)."""
    body = dict(payload, e=int(time.time()) + ttl_seconds)
    data = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).rstrip(b"=")
    mac = hmac.new(derive_key(secret, purpose), data, hashlib.sha256).digest()
    return (data + b"." + base64.urlsafe_b64encode(mac).rstrip(b"=")).decode()


def unsign(secret: str, purpose: str, token: str | None) -> dict | None:
    if not token or len(token) > 2000 or token.count(".") != 1:
        return None
    data, _, sig = token.encode().partition(b".")
    expected = base64.urlsafe_b64encode(hmac.new(derive_key(secret, purpose), data, hashlib.sha256).digest()).rstrip(b"=")
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        body = json.loads(base64.urlsafe_b64decode(data + b"=" * (-len(data) % 4)))
    except ValueError:
        return None
    if not isinstance(body, dict) or not isinstance(body.get("e"), int) or body["e"] < time.time():
        return None
    return body
