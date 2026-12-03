"""Temps réel : signaux de changement diffusés par SSE (docs/specs.md §8).

Principe :

- Après chaque changement utile (soumission, instance lancée ou arrêtée), le code publie un **signal** minimal :
  ``{"k": "sub" | "inst" | "msg", "e": event_id | None, "x": examen ?, "u": user_id}``. Il ne contient aucune donnée de score
  ou de réponse : un abonné qui le reçoit recharge simplement la partie de page concernée, avec ses propres droits.
- Sous PostgreSQL, ``publish`` fait ``pg_notify`` ; un thread par processus écoute (``LISTEN``) et redistribue aux abonnés
  locaux. Le même mécanisme fonctionne donc avec plusieurs processus web. Sous SQLite (tests, dev), la diffusion est
  directe, dans le processus.
- Chaque flux SSE regroupe les signaux (``coalesce``) : 800 étudiants qui soumettent en même temps ne déclenchent qu'un
  rechargement toutes les quelques secondes par page ouverte.
- Limites : nombre de flux par compte et au total, durée maximale d'un flux (le navigateur se reconnecte seul), et
  revérification périodique des droits (session révoquée, plateforme fermée, examen commencé…).
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

log = logging.getLogger("atelier.realtime")

CHANNEL = "atelier_rt"
# sub : soumission ; inst : instance lancée, arrêtée ou expirée ; msg : message d'un enseignant (u = auteur)
KINDS = ("sub", "inst", "msg")

Accept = Callable[[dict], bool]


class Subscription:
    def __init__(self, user_id: int, loop: asyncio.AbstractEventLoop, accept: Accept) -> None:
        self.user_id, self.loop, self.accept = user_id, loop, accept
        self.event = asyncio.Event()
        self.closed = False

    def offer(self, msg: dict) -> None:
        """Appelé depuis n'importe quel thread."""
        try:
            if self.closed or not self.accept(msg):
                return
            self.loop.call_soon_threadsafe(self.event.set)
        except RuntimeError:  # boucle fermée : le flux est terminé
            self.closed = True
        except Exception:  # noqa: BLE001 - un filtre défaillant ne doit pas bloquer la diffusion
            log.exception("filtre d'abonnement en échec")

    def close(self) -> None:
        self.closed = True
        try:
            self.loop.call_soon_threadsafe(self.event.set)
        except RuntimeError:
            pass


class Hub:
    """Abonnés locaux au processus."""

    def __init__(self, max_total: int = 2000, max_per_user: int = 4) -> None:
        self.max_total, self.max_per_user = max_total, max_per_user
        self._subs: set[Subscription] = set()
        self._lock = threading.Lock()

    def subscribe(self, user_id: int, accept: Accept) -> Subscription | None:
        """None si une limite est atteinte (trop de flux ouverts)."""
        loop = asyncio.get_running_loop()
        with self._lock:
            if len(self._subs) >= self.max_total:
                return None
            if sum(1 for s in self._subs if s.user_id == user_id) >= self.max_per_user:
                return None
            sub = Subscription(user_id, loop, accept)
            self._subs.add(sub)
            return sub

    def unsubscribe(self, sub: Subscription) -> None:
        sub.closed = True
        with self._lock:
            self._subs.discard(sub)

    def dispatch(self, msg: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            sub.offer(msg)

    def close_all(self) -> None:
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            sub.close()

    def __len__(self) -> int:
        with self._lock:
            return len(self._subs)


def message(kind: str, *, user_id: int, event_id: int | None = None, exam: bool = False) -> dict:
    return {"k": kind, "e": event_id, "x": bool(exam), "u": user_id}


def _valid(msg: object) -> bool:
    return (isinstance(msg, dict) and msg.get("k") in KINDS and isinstance(msg.get("u"), int)
            and (msg.get("e") is None or isinstance(msg.get("e"), int)) and isinstance(msg.get("x"), bool))


def publish(db: Session, hub: Hub, msg: dict) -> None:
    """À appeler **après** le commit du changement : l'abonné qui recharge doit le voir. N'échoue jamais."""
    try:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(select(func.pg_notify(CHANNEL, json.dumps(msg, separators=(",", ":")))))
            db.commit()
        else:
            hub.dispatch(msg)
    except Exception:  # noqa: BLE001 - un signal perdu ne doit pas faire échouer la soumission
        log.exception("publication temps réel en échec")
        db.rollback()


class PgListener:
    """Thread ``LISTEN`` : redistribue les notifications PostgreSQL aux abonnés du processus. Se reconnecte seul."""

    def __init__(self, database_url: str, hub: Hub) -> None:
        url = make_url(database_url).set(drivername="postgresql")
        self._conninfo = url.render_as_string(hide_password=False)
        self._hub = hub
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="realtime-listen", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        import psycopg

        delay = 1.0
        while not self._stop.is_set():
            try:
                with psycopg.connect(self._conninfo, autocommit=True, connect_timeout=5) as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    delay = 1.0
                    # Des signaux ont pu être perdus pendant la coupure : tout le monde recharge une fois.
                    self._hub.dispatch({"k": "reset"})
                    while not self._stop.is_set():
                        for n in conn.notifies(timeout=1.0):
                            try:
                                msg = json.loads(n.payload)
                            except ValueError:
                                continue
                            if _valid(msg):
                                self._hub.dispatch(msg)
            except Exception as exc:  # noqa: BLE001
                log.warning("écoute temps réel interrompue (%s), nouvelle tentative dans %.0f s", exc, delay)
                self._stop.wait(delay)
                delay = min(delay * 2, 30.0)
