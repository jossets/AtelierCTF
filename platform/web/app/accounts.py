"""Comptes : inscription avec code de classe, liens d'activation / réinitialisation, import CSV (docs/specs.md §3)."""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import as_utc, revoke_sessions
from .config import Settings
from .models import ActivationToken, Membership, Role, SchoolClass, TokenPurpose, User, utcnow
from .security import hash_password, hash_token, new_join_code, new_token, password_problem, verify_password

EMAIL_MAX = 254
NAME_MAX = 200
ROSTER_MAX_BYTES = 1_000_000
ROSTER_MAX_ROWS = 5000

_EMAIL_RE = re.compile(r"^[^@\s,;<>\"'()\[\]\\]+@[^@\s,;<>\"'()\[\]\\]+\.[^@\s,;<>\"'()\[\]\\]+$")


class AccountError(Exception):
    """Erreur affichable telle quelle à l'utilisateur."""


# --------------------------------------------------------------------------- normalisation

def normalize_email(raw: str | None) -> str | None:
    email = (raw or "").strip().lower()
    if not email or len(email) > EMAIL_MAX or not _EMAIL_RE.match(email):
        return None
    return email


def clean_name(raw: str | None) -> str | None:
    """Supprime les caractères de contrôle, compacte les espaces ; None si vide ou trop long."""
    text = "".join(c for c in (raw or "") if unicodedata.category(c)[0] != "C")
    text = " ".join(text.split())
    if not text or len(text) > NAME_MAX:
        return None
    return text


# --------------------------------------------------------------------------- classes

def create_class(db: Session, name: str, with_join_code: bool = True) -> SchoolClass:
    clean = clean_name(name)
    if clean is None or len(clean) > 120:
        raise AccountError("Nom de classe invalide.")
    if db.scalar(select(SchoolClass).where(SchoolClass.name == clean)):
        raise AccountError("Une classe porte déjà ce nom.")
    cls = SchoolClass(name=clean, join_code=_unique_join_code(db) if with_join_code else None)
    db.add(cls)
    db.flush()
    return cls


def regenerate_join_code(db: Session, cls: SchoolClass, enabled: bool = True) -> None:
    cls.join_code = _unique_join_code(db) if enabled else None


def _unique_join_code(db: Session) -> str:
    for _ in range(20):
        code = new_join_code()
        if not db.scalar(select(SchoolClass.id).where(SchoolClass.join_code == code)):
            return code
    raise RuntimeError("impossible de générer un code de classe unique")


def find_class_by_code(db: Session, code: str | None) -> SchoolClass | None:
    code = (code or "").strip().upper().replace(" ", "").replace("-", "")
    if not code or len(code) > 32:
        return None
    return db.scalar(select(SchoolClass).where(SchoolClass.join_code == code, SchoolClass.archived_at.is_(None)))


def _ensure_member(db: Session, user: User, cls: SchoolClass) -> None:
    if db.get(Membership, (user.id, cls.id)) is None:
        db.add(Membership(user_id=user.id, class_id=cls.id))


# --------------------------------------------------------------------------- inscription libre (atelier)

def register_student(db: Session, *, name: str, email: str, password: str, join_code: str) -> User:
    cls = find_class_by_code(db, join_code)
    if cls is None:
        raise AccountError("Code de classe inconnu.")
    clean = clean_name(name)
    if clean is None:
        raise AccountError("Indiquez votre nom (200 caractères au plus).")
    norm = normalize_email(email)
    if norm is None:
        raise AccountError("Adresse e-mail invalide.")
    if problem := password_problem(password, norm):
        raise AccountError(problem)
    if db.scalar(select(User.id).where(User.email == norm)):
        raise AccountError("Un compte existe déjà avec cette adresse : connectez-vous, ou demandez un lien de "
                           "réinitialisation à votre enseignant.")
    user = User(email=norm, name=clean, role=Role.student, password_hash=hash_password(password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # inscription simultanée avec la même adresse
        db.rollback()
        raise AccountError("Un compte existe déjà avec cette adresse.") from None
    _ensure_member(db, user, cls)
    return user


# --------------------------------------------------------------------------- liens d'activation / réinitialisation

def link_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/activate/{token}"


def issue_link(db: Session, user: User, purpose: TokenPurpose, settings: Settings,
               created_by: int | None = None) -> tuple[str, ActivationToken]:
    """Crée un lien à usage unique. Les liens précédents encore inutilisés de ce compte deviennent invalides."""
    now = utcnow()
    db.execute(update(ActivationToken)
               .where(ActivationToken.user_id == user.id, ActivationToken.used_at.is_(None))
               .values(used_at=now))
    hours = settings.activation_ttl_hours if purpose == TokenPurpose.activation else settings.reset_ttl_hours
    token = new_token()
    row = ActivationToken(user_id=user.id, token_hash=hash_token(token), purpose=purpose,
                          expires_at=now + timedelta(hours=hours), created_by=created_by, created_at=now)
    db.add(row)
    db.flush()
    return token, row


def lookup_link(db: Session, token: str) -> tuple[ActivationToken, User] | None:
    if not token or len(token) > 100:
        return None
    row = db.scalar(select(ActivationToken).where(ActivationToken.token_hash == hash_token(token)))
    if row is None or row.used_at is not None or as_utc(row.expires_at) <= utcnow():
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.anonymized_at is not None:
        return None
    return row, user


def use_link(db: Session, token: str, password: str) -> User:
    """Fixe le mot de passe via un lien. Usage unique, même en cas de double envoi simultané."""
    found = lookup_link(db, token)
    if found is None:
        raise AccountError("Ce lien est invalide, a expiré ou a déjà servi. Demandez-en un nouveau à votre enseignant.")
    row, user = found
    if problem := password_problem(password, user.email):
        raise AccountError(problem)
    now = utcnow()
    claimed = db.execute(update(ActivationToken)
                         .where(ActivationToken.id == row.id, ActivationToken.used_at.is_(None))
                         .values(used_at=now)).rowcount
    if claimed != 1:
        db.rollback()
        raise AccountError("Ce lien a déjà servi.")
    db.execute(update(ActivationToken)
               .where(ActivationToken.user_id == user.id, ActivationToken.used_at.is_(None))
               .values(used_at=now))
    user.password_hash = hash_password(password)
    revoke_sessions(db, user.id)  # une réinitialisation déconnecte partout
    return user


def change_password(db: Session, user: User, current: str, new: str, keep_session_id: int | None) -> None:
    if not verify_password(user.password_hash, current[:200]):
        raise AccountError("Mot de passe actuel incorrect.")
    if problem := password_problem(new, user.email):
        raise AccountError(problem)
    user.password_hash = hash_password(new)
    revoke_sessions(db, user.id, except_id=keep_session_id)


# --------------------------------------------------------------------------- enseignants

def create_teacher(db: Session, email: str, name: str, settings: Settings) -> tuple[User, str]:
    """Crée (ou promeut) un compte enseignant et renvoie un jeton d'activation."""
    norm = normalize_email(email)
    clean = clean_name(name)
    if norm is None or clean is None:
        raise AccountError("E-mail ou nom invalide.")
    user = db.scalar(select(User).where(User.email == norm))
    if user is None:
        user = User(email=norm, name=clean, role=Role.teacher, password_hash=None)
        db.add(user)
        db.flush()
    else:
        user.role = Role.teacher
        user.is_active = True
    purpose = TokenPurpose.activation if user.password_hash is None else TokenPurpose.reset
    token, _ = issue_link(db, user, purpose, settings)
    return user, token


# --------------------------------------------------------------------------- import CSV (nom, email)

def parse_roster(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """Lit un CSV « nom,email » (séparateur , ou ;, BOM et en-tête facultatifs). Renvoie (lignes, erreurs)."""
    if len(data) > ROSTER_MAX_BYTES:
        return [], [f"Fichier trop gros (maximum {ROSTER_MAX_BYTES // 1000} ko)."]
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # export Excel français
    first = text.split("\n", 1)[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    rows: list[tuple[str, str]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for lineno, cells in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter), start=1):
        cells = [c.strip() for c in cells]
        if not any(cells):
            continue
        if lineno == 1 and not any("@" in c for c in cells):
            continue  # en-tête
        if len(rows) >= ROSTER_MAX_ROWS:
            errors.append(f"Plus de {ROSTER_MAX_ROWS} lignes : le reste est ignoré.")
            break
        at = [i for i, c in enumerate(cells) if "@" in c]
        if len(cells) < 2 or len(at) != 1:
            errors.append(f"Ligne {lineno} : attendu « nom{delimiter}email ».")
            continue
        email = normalize_email(cells[at[0]])
        name = clean_name(" ".join(c for i, c in enumerate(cells) if i != at[0] and c))
        if email is None:
            errors.append(f"Ligne {lineno} : adresse e-mail invalide.")
            continue
        if name is None:
            errors.append(f"Ligne {lineno} : nom manquant ou trop long.")
            continue
        if email in seen:
            continue
        seen.add(email)
        rows.append((name, email))
    return rows, errors


@dataclass
class ImportedRow:
    name: str
    email: str
    status: str            # created | pending | existing | skipped_teacher | skipped_anonymized
    token: str | None = None  # jeton en clair : montré une seule fois, jamais stocké


def import_roster(db: Session, cls: SchoolClass, entries: list[tuple[str, str]], settings: Settings,
                  created_by: int | None) -> list[ImportedRow]:
    out: list[ImportedRow] = []
    for name, email in entries:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, name=name, role=Role.student, password_hash=None)
            db.add(user)
            db.flush()
            status = "created"
        elif user.anonymized_at is not None:
            out.append(ImportedRow(name, email, "skipped_anonymized"))
            continue
        elif user.role == Role.teacher:
            # Jamais de lien pour un compte enseignant via un import (prise de contrôle d'un autre compte).
            out.append(ImportedRow(user.name, email, "skipped_teacher"))
            continue
        else:
            status = "pending" if user.password_hash is None else "existing"
        _ensure_member(db, user, cls)
        token = None
        if user.password_hash is None:
            token, _ = issue_link(db, user, TokenPurpose.activation, settings, created_by=created_by)
        out.append(ImportedRow(user.name, email, status, token))
    return out


_STATUS_FR = {
    "created": "compte créé",
    "pending": "nouveau lien (compte pas encore activé)",
    "existing": "compte déjà actif",
    "skipped_teacher": "ignoré (compte enseignant)",
    "skipped_anonymized": "ignoré (compte anonymisé)",
}


def _csv_cell(value: str) -> str:
    """Neutralise les formules quand le fichier est ouvert dans un tableur (=, +, -, @…)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def roster_csv(rows: list[ImportedRow], base_url: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["nom", "email", "lien", "statut"])
    for r in rows:
        link = link_url(base_url, r.token) if r.token else ""
        w.writerow([_csv_cell(r.name), _csv_cell(r.email), link, _STATUS_FR[r.status]])
    return "﻿" + buf.getvalue()  # BOM : Excel reconnaît l'UTF-8
