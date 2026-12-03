"""Dépendances FastAPI communes."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Request
from pydantic import BeforeValidator
from sqlalchemy.orm import Session

from .config import Settings


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.sessionmaker() as session:
        request.state.db = session  # réutilisée par render() pour le cadre des pages (index, notifications)
        try:
            yield session
        finally:
            request.state.db = None


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


# Paramètre entier facultatif : un formulaire GET envoie « ?class_id= » pour « Toutes », qui vaut alors None.
OptInt = Annotated[int | None, BeforeValidator(lambda v: None if v == "" else v)]
