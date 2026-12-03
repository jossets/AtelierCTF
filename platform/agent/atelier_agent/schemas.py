"""Contrat de l'API de l'agent (docs/specs.md §6.1).

Le serveur web est de confiance, mais la validation est stricte quand même : un jeton volé ne doit permettre que de lancer
des images autorisées, sans privilèges, sans volume et avec des ressources bornées.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Noms utilisés dans les noms DNS, les noms de conteneurs et les routeurs Traefik : minuscules, chiffres, tirets.
BOX_RE = r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$"
SERVICE_RE = r"^[a-z0-9]([a-z0-9-]{0,18}[a-z0-9])?$"   # ≤ 20 : <uuid>-<service> tient dans un label DNS (63)
IMAGE_RE = r"^[a-z0-9][a-z0-9._/-]*(:[A-Za-z0-9._-]{1,128})?$"
_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_MEMORY = re.compile(r"^[1-9][0-9]{0,6}[kmg]?$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HttpSpec(_Strict):
    port: int = Field(ge=1, le=65535)
    route: Literal["path", "fqdn"] | None = None


class TcpSpec(_Strict):
    port: int = Field(ge=1, le=65535)
    publish: bool = False


class Resources(_Strict):
    memory: str | None = None   # ex. 256m
    cpus: float | None = Field(default=None, gt=0, le=64)
    pids: int | None = Field(default=None, ge=16, le=100_000)

    @field_validator("memory")
    @classmethod
    def _mem(cls, v):
        if v is not None and not _MEMORY.match(v.lower()):
            raise ValueError("format attendu : 256m, 1g…")
        return v.lower() if v else v


_TMPFS_FORBIDDEN = ("/proc", "/sys", "/dev")   # pseudo-systèmes du noyau : ne jamais les masquer


class TmpfsSpec(_Strict):
    """Point d'écriture en mémoire, surtout pour un service en ``read_only``. Toujours ``nosuid,nodev``.

    La taille est aussi bornée par la limite mémoire du conteneur (les pages d'un tmpfs sont comptées dans son cgroup) ;
    l'agent la ramène à cette limite.
    """
    path: str = Field(max_length=200, pattern=r"^(/[A-Za-z0-9_.-]+)+$")
    size: str = "64m"
    mode: str | None = Field(default=None, pattern=r"^[01]?[0-7]{3}$")   # octal, sticky permis, jamais setuid/setgid
    uid: int | None = Field(default=None, ge=0, le=65535)
    gid: int | None = Field(default=None, ge=0, le=65535)
    exec: bool = False                                                   # noexec par défaut

    @field_validator("path")
    @classmethod
    def _path(cls, v: str):
        parts = v.split("/")[1:]
        if any(p in (".", "..") for p in parts):
            raise ValueError("chemin non normalisé")
        if any(v == f or v.startswith(f + "/") for f in _TMPFS_FORBIDDEN):
            raise ValueError(f"tmpfs interdit sous {v}")
        return v

    @field_validator("size")
    @classmethod
    def _size(cls, v: str):
        if not _MEMORY.match(v.lower()):
            raise ValueError("format attendu : 16m, 1g…")
        return v.lower()


class ServiceSpec(_Strict):
    image: str = Field(max_length=200, pattern=IMAGE_RE)
    env: dict[str, str] = Field(default_factory=dict, max_length=50)
    http: HttpSpec | None = None
    tcp: list[TcpSpec] = Field(default_factory=list, max_length=8)
    resources: Resources = Field(default_factory=Resources)
    # Durcissement facultatif, demandé par le challenge (jamais imposé : les challenges d'élévation de privilèges
    # ont besoin d'un système de fichiers inscriptible et de binaires setuid).
    read_only: bool = False
    no_new_privileges: bool = False
    tmpfs: list[TmpfsSpec] = Field(default_factory=list, max_length=16)

    @field_validator("tmpfs")
    @classmethod
    def _tmpfs_unique(cls, v: list[TmpfsSpec]):
        paths = [t.path for t in v]
        if len(set(paths)) != len(paths):
            raise ValueError("tmpfs : chemin en double")
        return v

    @field_validator("env")
    @classmethod
    def _env(cls, v: dict[str, str]):
        for k, val in v.items():
            if not _ENV_KEY.match(k):
                raise ValueError(f"nom de variable invalide : {k!r}")
            if len(val) > 4096 or "\x00" in val:
                raise ValueError(f"valeur trop longue ou invalide : {k}")
        return v


class InstanceCreate(_Strict):
    instance_id: UUID                          # attribué par le serveur web (clé de sa table instances)
    user: int = Field(ge=1)
    box: str = Field(pattern=BOX_RE)
    kind: Literal["box", "xterm"] = "box"
    network_policy: Literal["isolated", "internet"] = "isolated"
    ttl: int = Field(ge=60)
    flag: str | None = Field(default=None, max_length=300)   # injecté dans FLAG (flags dynamiques, §7)
    services: dict[str, ServiceSpec] = Field(min_length=1, max_length=8)

    @field_validator("services")
    @classmethod
    def _names(cls, v: dict[str, ServiceSpec]):
        for name in v:
            if not re.match(SERVICE_RE, name):
                raise ValueError(f"nom de service invalide : {name!r}")
        return v


class Extend(_Strict):
    ttl: int = Field(ge=60)


class ServiceInfo(BaseModel):
    container: str
    state: str                    # état Docker : created, running, exited…
    host: str                     # nom DNS sur le réseau de l'étudiant (depuis son xterm ou ses autres instances)
    url: str | None = None        # accès web via Traefik
    tcp: dict[str, str] = {}      # « 22 » → « hôte:port » publié


class InstanceInfo(BaseModel):
    id: str
    user: int
    box: str
    kind: str
    network_policy: str
    state: Literal["starting", "running", "failed"]
    created_at: datetime
    expires_at: datetime
    services: dict[str, ServiceInfo]


class ReconcileItem(_Strict):
    id: UUID
    expires_at: datetime


class Reconcile(_Strict):
    instances: list[ReconcileItem] = Field(max_length=100_000)


class ReconcileResult(BaseModel):
    removed: list[str]            # présentes sur l'hôte mais inconnues de la base : arrêtées
    missing: list[str]            # attendues par la base mais absentes de l'hôte
    updated: int                  # expirations alignées sur la base
