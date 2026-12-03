from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "sqlite:///./atelier.db"


class Settings(BaseSettings):
    """Configuration lue dans l'environnement (préfixe ATELIER_) ou dans un fichier .env."""

    model_config = SettingsConfigDict(env_prefix="ATELIER_", env_file=".env", extra="ignore")

    environment: Literal["dev", "prod"] = "dev"
    # postgresql+psycopg://utilisateur:motdepasse@hote:5432/base  (SQLite accepté en dev et en test)
    database_url: str = DEFAULT_DATABASE_URL
    # Dépôt de travail des challenges (source de vérité, voir docs/specs.md §5.1)
    challs_dir: Path = Path("../../challs")
    # Originaux des fichiers modifiés depuis l'éditeur web (docs/specs.md §5.1) : indispensable pour le diff, le patch et l'annulation.
    edits_dir: Path = Path("../../.edits")
    # Sert à signer les cookies et à dériver les flags dynamiques : obligatoire, jamais commité.
    secret_key: SecretStr

    # Adresse publique de la plateforme, ex. https://ctf.exemple.org. Obligatoire en prod : les liens d'activation
    # sont construits à partir d'elle, jamais à partir de l'en-tête Host (sinon empoisonnement des liens envoyés).
    public_url: str | None = None
    # Cookies Secure + préfixe __Host-. Par défaut : activé en prod uniquement.
    cookie_secure: bool | None = None

    session_ttl_hours: int = 24 * 7       # durée maximale d'une session
    session_idle_hours: int = 24          # inactivité au-delà de laquelle la session expire
    activation_ttl_hours: int = 24 * 14   # liens d'activation (CTF de fin d'année : envoyés à l'avance)
    reset_ttl_hours: int = 24             # liens de réinitialisation
    login_max_attempts: int = 10          # échecs par (IP, e-mail) sur la fenêtre ci-dessous
    # Échecs par IP : large, car une salle de TP entière sort souvent par une seule IP (NAT de l'université).
    login_max_per_ip: int = 200
    register_max_per_ip: int = 100        # inscriptions par IP (une classe s'inscrit d'un coup)
    login_window_minutes: int = 15

    # E-mail (facultatif : sans SMTP, les liens se copient depuis l'interface enseignant)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True

    # Agent de challenges (docs/specs.md §6). Sans ATELIER_AGENT_URL, les instances sont désactivées.
    agent_url: str | None = None          # ex. http://agent:8100
    agent_token: SecretStr | None = None
    agent_host_name: str = "local"        # nom de l'hôte dans la table hosts
    agent_public_domain: str = "localhost"
    instance_ttl: int = 3600              # durée de vie par défaut d'une box (secondes)
    instance_extend: int = 3600           # une prolongation repart de maintenant + cette durée
    max_box_instances: int = 3            # au-delà, la plus ancienne est arrêtée
    xterm_image: str = "ctf-debian-xterm"
    xterm_ttl: int = 4 * 3600
    instance_sweep_interval: float = 60.0  # balayage des expirations + réconciliation avec l'agent ; 0 = désactivé

    # Questionnaires chronométrés (docs/specs.md §5.5)
    quiz_grace_seconds: float = 5.0        # s : sauvegardes encore acceptées après l'échéance (latence)
    quiz_sweep_interval: float = 5.0       # s : validation automatique des questionnaires échus ; 0 = désactivé

    # Temps réel (SSE, docs/specs.md §8)
    sse_coalesce_teacher: float = 2.0      # s : signaux regroupés avant un rechargement du tableau de bord
    sse_coalesce_student: float = 5.0      # s : idem pour le classement (beaucoup plus de pages ouvertes)
    sse_coalesce_notify: float = 1.0       # s : panneau de notifications (un message doit arriver vite)
    sse_heartbeat_seconds: float = 15.0
    sse_recheck_seconds: float = 60.0      # droits revérifiés (session révoquée, plateforme fermée, examen…)
    sse_max_seconds: float = 1800.0        # puis le navigateur se reconnecte
    sse_max_per_user: int = 8              # chaque page ouvre le flux des notifications (+ classement, tableau de bord)
    sse_max_total: int = 4000

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if self.environment == "prod":
            if len(self.secret_key.get_secret_value()) < 32:
                raise ValueError("ATELIER_SECRET_KEY doit faire au moins 32 caractères en production")
            if not self.public_url:
                raise ValueError("ATELIER_PUBLIC_URL est obligatoire en production")
        if self.public_url:
            self.public_url = self.public_url.rstrip("/")
        if self.agent_url:
            self.agent_url = self.agent_url.rstrip("/")
            if self.agent_token is None or len(self.agent_token.get_secret_value()) < 32:
                raise ValueError("ATELIER_AGENT_TOKEN (32 caractères au moins) est obligatoire avec ATELIER_AGENT_URL")
        if self.cookie_secure is None:
            self.cookie_secure = self.environment == "prod"
        return self

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
