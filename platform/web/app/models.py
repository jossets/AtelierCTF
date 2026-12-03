"""Modèle de données (docs/specs.md §3, §4, §5, §6, §9).

Types génériques : le même schéma tourne sur PostgreSQL (prod) et SQLite (tests).
Les dates sont stockées en UTC avec fuseau.
"""
from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, JSONType


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _enum(cls: type[enum.Enum]) -> Enum:
    """Énumération stockée en texte (valeur, pas nom) avec contrainte CHECK, sans type natif."""
    return Enum(
        cls,
        native_enum=False,
        length=20,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda e: [m.value for m in e],
    )


class Role(enum.StrEnum):
    teacher = "teacher"  # contrôle total (équivalent admin)
    student = "student"


class EventMode(enum.StrEnum):
    atelier = "atelier"
    examen = "examen"


class NetworkPolicy(enum.StrEnum):
    isolated = "isolated"
    internet = "internet"


class Visibility(enum.StrEnum):
    public = "public"
    event = "event"


class ValidationType(enum.StrEnum):
    flag = "flag"
    qcm = "qcm"
    none = "none"


class SubmissionKind(enum.StrEnum):
    flag = "flag"
    qcm = "qcm"


class QuizState(enum.StrEnum):
    started = "started"
    submitted = "submitted"
    auto_submitted = "auto_submitted"


class InstanceKind(enum.StrEnum):
    xterm = "xterm"
    box = "box"


class InstanceState(enum.StrEnum):
    starting = "starting"
    running = "running"
    stopping = "stopping"
    stopped = "stopped"
    failed = "failed"


class TokenPurpose(enum.StrEnum):
    activation = "activation"
    reset = "reset"


def _tz() -> DateTime:
    return DateTime(timezone=True)


# --------------------------------------------------------------------------- hôtes

class Host(Base):
    """Serveur de challenges (un agent par hôte, §6.1)."""

    __tablename__ = "hosts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    agent_url: Mapped[str] = mapped_column(String(300))
    public_domain: Mapped[str] = mapped_column(String(253))  # domaine des labs, ex. lab01.exemple.org
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_instances: Mapped[int] = mapped_column(Integer, default=300)
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)


# --------------------------------------------------------------------------- comptes et classes

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # toujours en minuscules
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(_enum(Role), default=Role.student)
    password_hash: Mapped[str | None] = mapped_column(String(255))  # NULL tant que le compte n'est pas activé
    locale: Mapped[str] = mapped_column(String(5), default="fr")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(_tz())
    anonymized_at: Mapped[datetime | None] = mapped_column(_tz())  # conservation 1 an (§9)

    classes: Mapped[list["SchoolClass"]] = relationship(secondary="memberships", back_populates="members")


class ActivationToken(Base):
    """Lien d'activation ou de réinitialisation. Seul le hachage du jeton est stocké."""

    __tablename__ = "activation_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hexadécimal
    purpose: Mapped[TokenPurpose] = mapped_column(_enum(TokenPurpose))
    expires_at: Mapped[datetime] = mapped_column(_tz())
    used_at: Mapped[datetime | None] = mapped_column(_tz())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)


class UserSession(Base):
    """Session de connexion côté serveur. Le cookie porte le jeton ; seul son hachage est stocké."""

    __tablename__ = "sessions"
    __table_args__ = (Index("ix_sessions_expires_at", "expires_at"),)  # purge

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(_tz())      # durée maximale
    last_seen_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)  # expiration par inactivité
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip: Mapped[str | None] = mapped_column(String(45))


class SchoolClass(Base):
    __tablename__ = "classes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    join_code: Mapped[str | None] = mapped_column(String(32), unique=True)  # inscription libre en atelier
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(_tz())

    members: Mapped[list[User]] = relationship(secondary="memberships", back_populates="classes")


class Membership(Base):
    __tablename__ = "memberships"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), primary_key=True)
    joined_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)


# --------------------------------------------------------------------------- challenges (index des fichiers git)

class ChallengeSet(Base):
    """Un « jeu » de challenges = un dossier avec set.yml. Index reconstruit depuis les fichiers."""

    __tablename__ = "challenge_sets"

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    path: Mapped[str] = mapped_column(String(500))  # relatif à challs_dir, séparateur /
    theme: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(200))
    label: Mapped[str | None] = mapped_column(String(200))
    quiz_duration: Mapped[int | None] = mapped_column(Integer)  # secondes ; non nul = questionnaire chronométré (§5.5)
    spec: Mapped[dict] = mapped_column(JSONType)
    content_hash: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    synced_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)

    challenges: Mapped[list["Challenge"]] = relationship(back_populates="set")


class Challenge(Base):
    __tablename__ = "challenges"
    __table_args__ = (Index("ix_challenges_category", "category"),)

    id: Mapped[str] = mapped_column(String(200), primary_key=True)  # id stable de challenge.yml
    set_id: Mapped[str] = mapped_column(ForeignKey("challenge_sets.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(500))  # dossier du challenge, relatif à challs_dir
    title: Mapped[dict] = mapped_column(JSONType)  # {"fr": ..., "en": ...}
    category: Mapped[str] = mapped_column(String(200), default="")
    points: Mapped[int] = mapped_column(Integer, default=0)
    visibility: Mapped[Visibility] = mapped_column(_enum(Visibility), default=Visibility.public)
    position: Mapped[int] = mapped_column(Integer, default=0)
    validation_type: Mapped[ValidationType] = mapped_column(_enum(ValidationType))
    spec: Mapped[dict] = mapped_column(JSONType)  # challenge.yml complet : contient flag et bonnes réponses, jamais exposé tel quel
    content_hash: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    synced_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)

    set: Mapped[ChallengeSet] = relationship(back_populates="challenges")


# --------------------------------------------------------------------------- events

class Event(Base):
    __tablename__ = "events"
    __table_args__ = (CheckConstraint("ends_at > starts_at", name="dates"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    mode: Mapped[EventMode] = mapped_column(_enum(EventMode), default=EventMode.atelier)
    network_policy: Mapped[NetworkPolicy | None] = mapped_column(_enum(NetworkPolicy))  # NULL = réglage global
    starts_at: Mapped[datetime] = mapped_column(_tz())
    ends_at: Mapped[datetime] = mapped_column(_tz())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)


class EventClass(Base):
    __tablename__ = "event_classes"

    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), primary_key=True)


class EventUser(Base):
    """Étudiants inscrits individuellement (en plus des classes)."""

    __tablename__ = "event_users"

    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class EventChallenge(Base):
    __tablename__ = "event_challenges"

    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id", ondelete="CASCADE"), primary_key=True)


# --------------------------------------------------------------------------- soumissions et scores

class Submission(Base):
    """Toute tentative, juste ou fausse (tableau de bord enseignant, détection de partage de flag)."""

    __tablename__ = "submissions"
    __table_args__ = (
        Index("ix_submissions_user_id_challenge_id", "user_id", "challenge_id"),
        Index("ix_submissions_event_id_created_at", "event_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id", ondelete="CASCADE"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"))
    kind: Mapped[SubmissionKind] = mapped_column(_enum(SubmissionKind))
    correct: Mapped[bool] = mapped_column(Boolean)
    answer: Mapped[object | None] = mapped_column(JSONType)  # flag : texte ; QCM : liste des choix cochés
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)


class Solve(Base):
    """Point marqué : au plus une ligne par (étudiant, challenge) hors event, et par (étudiant, challenge, event) dans un event."""

    __tablename__ = "solves"
    __table_args__ = (
        Index("uq_solves_free", "user_id", "challenge_id", unique=True,
              sqlite_where=text("event_id IS NULL"), postgresql_where=text("event_id IS NULL")),
        Index("uq_solves_event", "user_id", "challenge_id", "event_id", unique=True,
              sqlite_where=text("event_id IS NOT NULL"), postgresql_where=text("event_id IS NOT NULL")),
        Index("ix_solves_event_id_solved_at", "event_id", "solved_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id", ondelete="CASCADE"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    points: Mapped[int] = mapped_column(Integer)
    solved_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)


class QuizAttempt(Base):
    """Passage d'un questionnaire chronométré (§5.5). Une seule tentative active ; un enseignant peut l'archiver (reset)."""

    __tablename__ = "quiz_attempts"
    __table_args__ = (
        Index("uq_quiz_attempts_free", "user_id", "set_id", unique=True,
              sqlite_where=text("archived_at IS NULL AND event_id IS NULL"),
              postgresql_where=text("archived_at IS NULL AND event_id IS NULL")),
        Index("uq_quiz_attempts_event", "user_id", "set_id", "event_id", unique=True,
              sqlite_where=text("archived_at IS NULL AND event_id IS NOT NULL"),
              postgresql_where=text("archived_at IS NULL AND event_id IS NOT NULL")),
        Index("ix_quiz_attempts_state_deadline_at", "state", "deadline_at"),  # balayage des échéances
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    set_id: Mapped[str] = mapped_column(ForeignKey("challenge_sets.id", ondelete="CASCADE"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)
    deadline_at: Mapped[datetime] = mapped_column(_tz())  # le serveur fait foi
    submitted_at: Mapped[datetime | None] = mapped_column(_tz())
    state: Mapped[QuizState] = mapped_column(_enum(QuizState), default=QuizState.started)
    answers: Mapped[dict] = mapped_column(JSONType, default=dict)  # {challenge_id: [indices cochés]}
    archived_at: Mapped[datetime | None] = mapped_column(_tz())
    archived_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# --------------------------------------------------------------------------- instances

class Instance(Base):
    __tablename__ = "instances"
    __table_args__ = (
        Index("ix_instances_user_id_state", "user_id", "state"),
        Index("ix_instances_state_expires_at", "state", "expires_at"),
        # Une seule instance active par (étudiant, box) : deux clics simultanés ne lancent pas deux instances.
        Index("uq_instances_active_box", "user_id", "box", unique=True,
              sqlite_where=text("state IN ('starting', 'running')"),
              postgresql_where=text("state IN ('starting', 'running')")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # UUID, aussi utilisé dans les labels Docker
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"))
    challenge_id: Mapped[str | None] = mapped_column(ForeignKey("challenges.id", ondelete="SET NULL"))  # NULL pour le xterm
    kind: Mapped[InstanceKind] = mapped_column(_enum(InstanceKind), default=InstanceKind.box)
    box: Mapped[str] = mapped_column(String(160))
    state: Mapped[InstanceState] = mapped_column(_enum(InstanceState), default=InstanceState.starting)
    info: Mapped[dict | None] = mapped_column(JSONType)  # URLs, ports publiés
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(_tz())
    stopped_at: Mapped[datetime | None] = mapped_column(_tz())


class Broadcast(Base):
    """Message d'un enseignant, affiché dans le panneau de notifications des étudiants visés (docs/specs.md §8).

    Cible : tout le monde (class_id et event_id NULL), une classe, ou les inscrits d'un event."""

    __tablename__ = "broadcasts"
    __table_args__ = (Index("ix_broadcasts_expires_at", "expires_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(String(500))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    class_id: Mapped[int | None] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(_tz())

    author: Mapped[User | None] = relationship()


class PlatformSetting(Base):
    """Réglages globaux : plateforme ouverte ou fermée, politique réseau par défaut…"""

    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[object] = mapped_column(JSONType)
    updated_at: Mapped[datetime] = mapped_column(_tz(), default=utcnow, onupdate=utcnow)
