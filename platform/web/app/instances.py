"""Cycle de vie des instances côté serveur web (docs/specs.md §6) : la base fait foi, l'agent exécute.

Règles :
- au plus ``max_box_instances`` boxes actives par étudiant ; au-delà, la plus ancienne est arrêtée ;
- une seule instance active par (étudiant, box) : relancer renvoie l'instance existante ;
- le terminal (xterm) ne compte pas dans le quota ;
- tous les conteneurs d'un étudiant vont sur le même hôte (son réseau y est), mémorisé dans ``users.host_id``.

Le verrou par étudiant (``SELECT … FOR UPDATE`` sur sa ligne ``users``, PostgreSQL) n'est tenu que le temps de décider et
d'écrire la ligne ``starting`` : l'appel à l'agent, lent, se fait après le commit. L'index unique partiel
``uq_instances_active_box`` couvre le reste.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import events
from .agent_client import Agent, AgentError
from .auth import as_utc
from .config import Settings
from .models import (
    Challenge,
    Host,
    Instance,
    InstanceKind,
    InstanceState,
    PlatformSetting,
    User,
    ValidationType,
    utcnow,
)
from .security import dynamic_flag

log = logging.getLogger("atelier.instances")

ACTIVE = (InstanceState.starting, InstanceState.running)
XTERM_BOX = "xterm"
NETWORK_POLICY_KEY = "network_policy"


class InstanceError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


# --------------------------------------------------------------------------- réglages et hôte

def network_policy(db: Session) -> str:
    row = db.get(PlatformSetting, NETWORK_POLICY_KEY)
    return row.value if row is not None and row.value in ("isolated", "internet") else "isolated"


def set_network_policy(db: Session, value: str) -> None:
    if value not in ("isolated", "internet"):
        raise InstanceError("politique réseau inconnue")
    row = db.get(PlatformSetting, NETWORK_POLICY_KEY)
    if row is None:
        db.add(PlatformSetting(key=NETWORK_POLICY_KEY, value=value))
    else:
        row.value = value


def ensure_host(db: Session, settings: Settings) -> Host:
    """Hôte unique décrit par la configuration (le multi-hôte viendra avec l'étape production)."""
    host = db.scalar(select(Host).where(Host.name == settings.agent_host_name))
    if host is None:
        host = Host(name=settings.agent_host_name, agent_url=settings.agent_url or "",
                    public_domain=settings.agent_public_domain)
        db.add(host)
        db.flush()
    else:
        host.agent_url = settings.agent_url or ""
        host.public_domain = settings.agent_public_domain
    return host


# --------------------------------------------------------------------------- description des boxes

@dataclass
class BoxPlan:
    box: str
    services: dict
    ttl: int
    shared: bool


def _tmpfs(box: str, t) -> dict:
    """Entrée ``tmpfs`` de set.yml (validée en détail par l'agent). ``mode`` doit être une chaîne : non citée, YAML lit
    ``0700`` comme l'entier 448 et ``1777`` comme 1777 décimal."""
    if not isinstance(t, dict) or not isinstance(t.get("path"), str):
        raise InstanceError(f"box « {box} » : entrée tmpfs invalide (path attendu)", 500)
    if "mode" in t and not isinstance(t["mode"], str):
        raise InstanceError(f"box « {box} » : tmpfs {t['path']} : écrire le mode entre guillemets (\"0700\")", 500)
    return {k: t[k] for k in ("path", "size", "mode", "uid", "gid", "exec") if k in t}


def box_plan(ch: Challenge, settings: Settings) -> BoxPlan | None:
    """Box du challenge (sinon celle du jeu), au format attendu par l'agent. None si le challenge n'en a pas."""
    name = ch.spec.get("box") or ch.set.spec.get("box")
    if not name:
        return None
    boxes = {**(ch.set.spec.get("boxes") or {}), **(ch.spec.get("boxes") or {})}
    spec = boxes.get(name)
    if not isinstance(spec, dict) or not isinstance(spec.get("services"), dict) or not spec["services"]:
        raise InstanceError(f"la box « {name} » n'est pas définie dans set.yml", 500)
    services = {}
    for sname, s in spec["services"].items():
        out: dict = {"image": str(s["image"])}
        if isinstance(s.get("env"), dict):
            out["env"] = {str(k): str(v) for k, v in s["env"].items()}
        if isinstance(s.get("http"), dict):
            out["http"] = {"port": int(s["http"]["port"])}
            if s["http"].get("route") in ("path", "fqdn"):
                out["http"]["route"] = s["http"]["route"]
        if isinstance(s.get("tcp"), list):
            out["tcp"] = [{"port": int(t["port"]), "publish": bool(t.get("publish"))} for t in s["tcp"]]
        if isinstance(s.get("resources"), dict):
            out["resources"] = {k: s["resources"][k] for k in ("memory", "cpus", "pids") if k in s["resources"]}
        for opt in ("read_only", "no_new_privileges"):
            if s.get(opt):
                out[opt] = True
        if isinstance(s.get("tmpfs"), list):
            out["tmpfs"] = [_tmpfs(name, t) for t in s["tmpfs"]]
        services[str(sname)] = out
    return BoxPlan(box=str(name), services=services, ttl=int(spec.get("ttl") or settings.instance_ttl),
                   shared=bool(spec.get("shared")))


def challenge_flag(ch: Challenge, user: User, settings: Settings) -> str | None:
    v = ch.spec.get("validation") or {}
    if ch.validation_type == ValidationType.flag and v.get("dynamic"):
        return dynamic_flag(settings.secret_key.get_secret_value(), user.id, ch.id, str(v.get("prefix", "")))
    return None


FLAG_MARK = "{{ flag }}"
FLAGS_MARK = "{{ flags_json }}"   # docs/specs.md §7 : tous les flags dynamiques d'une box partagée par plusieurs challenges
MAX_ENV_VALUE = 4096              # limite de l'agent par variable (platform/agent/atelier_agent/schemas.py)


def _box_name(ch: Challenge) -> str | None:
    return ch.spec.get("box") or ch.set.spec.get("box")


def box_flags(db: Session, ch: Challenge, box: str, user: User, settings: Settings) -> dict[str, str]:
    """Flags dynamiques, pour cet étudiant, de tous les challenges actifs du jeu de ``ch`` qui lancent la box ``box``.

    Une box n'existe qu'une fois par étudiant, quel que soit le challenge qui l'a lancée : elle reçoit donc les flags
    de tous ses challenges. Les boxes sont définies par jeu : on ne regarde pas les autres jeux.
    """
    out = {}
    for other in db.scalars(select(Challenge).where(Challenge.set_id == ch.set_id, Challenge.active.is_(True))
                            .order_by(Challenge.id)):
        if _box_name(other) == box and (flag := challenge_flag(other, user, settings)) is not None:
            out[other.id] = flag
    return out


def render_env(services: dict, values: dict[str, str]) -> dict:
    """Remplace les marqueurs (``{{ flag }}``, ``{{ flags_json }}``) dans les variables d'environnement des services."""
    def render(v: str) -> str:
        for mark, value in values.items():
            v = v.replace(mark, value)
        if len(v) > MAX_ENV_VALUE:
            raise InstanceError("variable d'environnement trop longue (trop de flags pour une box ?)", 500)
        return v
    return {name: {**svc, "env": {k: render(v) for k, v in svc.get("env", {}).items()}} if svc.get("env") else svc
            for name, svc in services.items()}


def _uses(services: dict, mark: str) -> bool:
    return any(mark in v for svc in services.values() for v in (svc.get("env") or {}).values())


# --------------------------------------------------------------------------- lecture

def active_instances(db: Session, user_id: int, kind: InstanceKind | None = None) -> list[Instance]:
    stmt = select(Instance).where(Instance.user_id == user_id, Instance.state.in_(ACTIVE),
                                  Instance.expires_at > utcnow())
    if kind is not None:
        stmt = stmt.where(Instance.kind == kind)
    return list(db.scalars(stmt.order_by(Instance.created_at)))


def active_for_box(db: Session, user_id: int, box: str) -> Instance | None:
    return db.scalar(select(Instance).where(Instance.user_id == user_id, Instance.box == box,
                                            Instance.state.in_(ACTIVE), Instance.expires_at > utcnow()))


def is_active(inst: Instance | None) -> bool:
    return inst is not None and inst.state in ACTIVE and as_utc(inst.expires_at) > utcnow()


# --------------------------------------------------------------------------- démarrage

def _lock_user(db: Session, user_id: int) -> None:
    db.execute(select(User.id).where(User.id == user_id).with_for_update())  # sans effet sur SQLite (tests)


def _expire_stale(db: Session, user_id: int) -> None:
    """Instances échues encore marquées actives : libère l'index unique avant d'en créer une nouvelle."""
    for inst in db.scalars(select(Instance).where(Instance.user_id == user_id, Instance.state.in_(ACTIVE),
                                                  Instance.expires_at <= utcnow())):
        inst.state, inst.stopped_at = InstanceState.stopped, utcnow()


def _launch(db: Session, agent: Agent, settings: Settings, user: User, *, box: str, kind: InstanceKind,
            services: dict, ttl: int, challenge_id: str | None, flag: str | None, quota: bool,
            flags: dict[str, str] | None = None) -> Instance:
    host = ensure_host(db, settings)
    _lock_user(db, user.id)
    _expire_stale(db, user.id)
    existing = active_for_box(db, user.id, box)
    if existing is not None:
        db.commit()
        return existing
    to_stop: list[Instance] = []
    if quota:
        boxes = active_instances(db, user.id, InstanceKind.box)
        to_stop = boxes[: max(0, len(boxes) - settings.max_box_instances + 1)]
        for old in to_stop:
            old.state = InstanceState.stopping
    if user.host_id is None:
        user.host_id = host.id
    now = utcnow()
    inst = Instance(id=str(uuid.uuid4()), user_id=user.id, host_id=user.host_id, challenge_id=challenge_id, kind=kind,
                    box=box, state=InstanceState.starting, created_at=now, expires_at=now + timedelta(seconds=ttl))
    db.add(inst)
    try:
        db.commit()  # libère le verrou : l'appel à l'agent peut être long
    except IntegrityError:  # même box lancée au même moment dans un autre onglet
        db.rollback()
        existing = active_for_box(db, user.id, box)
        if existing is None:
            raise InstanceError("lancement simultané, réessayez", 409) from None
        return existing

    for old in to_stop:
        _stop_on_agent(db, agent, old)

    marks = {}
    if flag is not None:
        marks[FLAG_MARK] = flag
    if flags is not None:
        marks[FLAGS_MARK] = json.dumps(flags, separators=(",", ":"), sort_keys=True)
    try:
        services = render_env(services, marks)
    except InstanceError as exc:
        inst.state, inst.stopped_at = InstanceState.failed, utcnow()
        inst.info = {"error": exc.message}
        db.commit()
        raise
    payload = {"instance_id": inst.id, "user": user.id, "box": box, "kind": kind.value,
               "network_policy": events.network_policy_override(events.active_event(db, user)) or network_policy(db),
               "ttl": ttl, "flag": flag, "services": services}
    try:
        info = agent.create(payload)
    except AgentError as exc:
        inst.state, inst.stopped_at = InstanceState.failed, utcnow()
        inst.info = {"error": exc.message}
        db.commit()
        log.warning("échec du lancement %s (%s) : %s", inst.id, box, exc.message)
        raise InstanceError(f"Lancement impossible : {exc.message}", 502 if exc.status >= 500 else 409) from None
    _apply_info(inst, info)
    db.commit()
    return inst


def _apply_info(inst: Instance, info: dict) -> None:
    inst.info = {"services": info.get("services", {}), "network_policy": info.get("network_policy")}
    inst.state = InstanceState.failed if info.get("state") == "failed" else InstanceState.running
    if info.get("expires_at"):
        inst.expires_at = datetime.fromisoformat(info["expires_at"].replace("Z", "+00:00"))


def start_box(db: Session, agent: Agent, settings: Settings, user: User, ch: Challenge) -> Instance:
    plan = box_plan(ch, settings)
    if plan is None:
        raise InstanceError("Ce challenge n'a pas d'instance à lancer.")
    if plan.shared:
        raise InstanceError("Cette instance est partagée : c'est un enseignant qui la démarre.")
    if plan.box == XTERM_BOX:
        raise InstanceError("nom de box réservé : xterm", 500)
    flags = box_flags(db, ch, plan.box, user, settings) if _uses(plan.services, FLAGS_MARK) else None
    return _launch(db, agent, settings, user, box=plan.box, kind=InstanceKind.box, services=plan.services,
                   ttl=plan.ttl, challenge_id=ch.id, flag=challenge_flag(ch, user, settings), quota=True,
                   flags=flags)


def start_xterm(db: Session, agent: Agent, settings: Settings, user: User) -> Instance:
    services = {"main": {"image": settings.xterm_image, "http": {"port": 80}}}
    return _launch(db, agent, settings, user, box=XTERM_BOX, kind=InstanceKind.xterm, services=services,
                   ttl=settings.xterm_ttl, challenge_id=None, flag=None, quota=False)


# --------------------------------------------------------------------------- prolongation, arrêt

def owned_active(db: Session, user: User, instance_id: str) -> Instance:
    inst = db.get(Instance, instance_id)
    if inst is None or inst.user_id != user.id or not is_active(inst):
        raise InstanceError("Instance introuvable ou déjà arrêtée.", 404)
    return inst


def extend(db: Session, agent: Agent, settings: Settings, inst: Instance) -> Instance:
    ttl = settings.xterm_ttl if inst.kind == InstanceKind.xterm else settings.instance_extend
    try:
        info = agent.extend(inst.id, ttl)
    except AgentError as exc:
        if exc.status == 404:  # disparue côté hôte
            inst.state, inst.stopped_at = InstanceState.stopped, utcnow()
            db.commit()
            raise InstanceError("L'instance n'existe plus sur l'hôte.", 404) from None
        raise InstanceError(f"Prolongation impossible : {exc.message}", 502) from None
    _apply_info(inst, info)
    db.commit()
    return inst


def _stop_on_agent(db: Session, agent: Agent, inst: Instance) -> None:
    try:
        agent.delete(inst.id)
    except AgentError as exc:  # l'agent la supprimera de toute façon à l'expiration ou à la réconciliation
        log.warning("arrêt de %s non confirmé par l'agent : %s", inst.id, exc.message)
    inst.state, inst.stopped_at = InstanceState.stopped, utcnow()
    db.commit()


def stop(db: Session, agent: Agent, inst: Instance) -> None:
    inst.state = InstanceState.stopping
    db.commit()
    _stop_on_agent(db, agent, inst)


# --------------------------------------------------------------------------- balayage périodique

def sweep(db: Session, agent: Agent) -> dict:
    """Marque les instances échues comme arrêtées puis aligne l'agent sur la base (POST /reconcile)."""
    now = utcnow()
    expired = 0
    users: set[int] = set()
    for inst in db.scalars(select(Instance).where(Instance.state.in_(ACTIVE + (InstanceState.stopping,)),
                                                  Instance.expires_at <= now)):
        inst.state, inst.stopped_at = InstanceState.stopped, now
        expired += 1
        users.add(inst.user_id)
    db.commit()
    active = db.scalars(select(Instance).where(Instance.state.in_(ACTIVE)))
    result = agent.reconcile([{"id": i.id, "expires_at": as_utc(i.expires_at).isoformat()} for i in active])
    for iid in result.get("missing", []):  # perdue côté hôte (redémarrage, nettoyage manuel…)
        inst = db.get(Instance, iid)
        if inst is not None and inst.state == InstanceState.running:
            inst.state, inst.stopped_at = InstanceState.failed, now
            users.add(inst.user_id)
    db.commit()
    return {"expired": expired, **result, "users": sorted(users)}


# --------------------------------------------------------------------------- variables des énoncés

def statement_box(inst: Instance | None) -> dict | None:
    """Valeurs de ``{{ box.<service>.url|host|tcp.<port> }}`` pour l'instance en marche."""
    if not is_active(inst) or not inst.info:
        return None
    out = {}
    for name, svc in (inst.info.get("services") or {}).items():
        tcp = {str(k): v for k, v in (svc.get("tcp") or {}).items()}
        out[name] = {"url": svc.get("url") or "", "host": svc.get("host") or "", "tcp": tcp}
    return out
