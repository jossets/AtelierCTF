from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Configuration de l'agent (préfixe ATELIER_AGENT_)."""

    model_config = SettingsConfigDict(env_prefix="ATELIER_AGENT_", env_file=".env", extra="ignore")

    # Jeton partagé avec le serveur web (en-tête Authorization: Bearer). 32 caractères au moins.
    token: SecretStr

    # Préfixe des conteneurs, réseaux et labels : plusieurs plateformes (ou les tests) peuvent partager un Docker.
    scope: str = "atelier"

    # Nom DNS public des labs sur cet hôte : sert aux URL (mode path ou fqdn) et aux adresses hôte:port publiées.
    public_host: str = "localhost"
    public_port: int | None = None    # port HTTP(S) de Traefik s'il n'est pas standard (dev : 8080)
    url_scheme: Literal["http", "https"] = "http"
    # fqdn (défaut) : une origine par instance, seule vraie isolation entre instances dans le navigateur. Elle
    # s'impose aux services, même s'ils indiquent « route: path ».
    # path : repli sans DNS wildcard ; toutes les instances partagent une origine (voir docs/specs.md §6.3).
    route_mode: Literal["path", "fqdn"] = "fqdn"

    # Traefik (provider HTTP : il lit GET /traefik/config) : conteneur à relier aux réseaux des étudiants qui ont une
    # instance web.
    traefik_container: str | None = None
    traefik_entrypoint: str = "web"
    traefik_middlewares: str = ""                   # ex. « atelier-auth@file » (ForwardAuth), ajoutés à chaque routeur
    traefik_tls: bool = False

    # Seules ces images peuvent être lancées (motifs fnmatch) ; elles doivent déjà être présentes sur l'hôte.
    image_patterns: Annotated[list[str], NoDecode] = ["ctf-*", "atelier/*"]

    publish_ip: str = "0.0.0.0"
    # Image du relais TCP (l'image de l'agent elle-même) : nécessaire pour publier un port en « isolated ».
    relay_image: str | None = None
    port_min: int = 20000
    port_max: int = 29999

    max_instances: int = 300          # par hôte
    max_ttl: int = 48 * 3600          # secondes, création et prolongation
    default_memory: str = "512m"
    max_memory_mb: int = 2048
    default_cpus: float = 1.0
    max_cpus: float = 2.0
    default_pids: int = 256
    max_pids: int = 1024
    create_concurrency: int = 8       # créations simultanées (pic : toute une salle clique en même temps)

    state_file: Path | None = Path("/var/lib/atelier-agent/state.json")  # None : en mémoire (tests)
    cleanup_interval: float = 30.0    # secondes ; 0 = pas de boucle (tests)

    @field_validator("image_patterns", mode="before")
    @classmethod
    def _split(cls, v):
        if isinstance(v, str):
            return [p.strip() for p in v.split(",") if p.strip()]
        return v

    @model_validator(mode="after")
    def _check(self) -> "AgentSettings":
        if len(self.token.get_secret_value()) < 32:
            raise ValueError("ATELIER_AGENT_TOKEN doit faire au moins 32 caractères")
        if not (1024 <= self.port_min <= self.port_max <= 65535):
            raise ValueError("plage de ports invalide")
        if not self.scope.isalnum() or not self.scope.islower():
            raise ValueError("ATELIER_AGENT_SCOPE : lettres minuscules et chiffres uniquement")
        return self


@lru_cache
def get_settings() -> AgentSettings:
    return AgentSettings()  # type: ignore[call-arg]
