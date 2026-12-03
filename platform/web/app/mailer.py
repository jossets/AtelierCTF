"""Envoi d'e-mails (facultatif). Sans SMTP configuré, les liens se copient depuis l'interface enseignant."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from .config import Settings

log = logging.getLogger("atelier.mail")


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self.s = settings

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()  # la politique par défaut refuse les retours à la ligne dans les en-têtes
        msg["From"] = self.s.smtp_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=20) as smtp:
            if self.s.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if self.s.smtp_user and self.s.smtp_password:
                smtp.login(self.s.smtp_user, self.s.smtp_password.get_secret_value())
            smtp.send_message(msg)


def make_mailer(settings: Settings) -> Mailer | None:
    return SmtpMailer(settings) if settings.smtp_enabled else None


def send_all(mailer: Mailer, messages: list[tuple[str, str, str]]) -> None:
    """Tâche de fond : un échec n'interrompt pas les envois suivants. Les liens ne sont jamais journalisés."""
    for to, subject, body in messages:
        try:
            mailer.send(to, subject, body)
        except Exception:  # noqa: BLE001
            log.exception("échec de l'envoi à %s", to)


def link_message(name: str, link: str, purpose: str, hours: int) -> tuple[str, str]:
    if purpose == "activation":
        subject = "AtelierCTF : activez votre compte"
        intro = "Un compte a été créé pour vous sur la plateforme AtelierCTF."
        action = "Pour choisir votre mot de passe et activer le compte"
    else:
        subject = "AtelierCTF : réinitialisation du mot de passe"
        intro = "Un enseignant a demandé la réinitialisation de votre mot de passe AtelierCTF."
        action = "Pour choisir un nouveau mot de passe"
    days = f"{hours // 24} jours" if hours >= 48 else f"{hours} heures"
    body = (f"Bonjour {name},\n\n{intro}\n\n{action}, ouvrez ce lien (valable {days}, utilisable une seule fois) :\n\n"
            f"{link}\n\nSi vous n'êtes pas concerné(e), ignorez ce message.\n")
    return subject, body
