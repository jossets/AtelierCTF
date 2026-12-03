"""Commandes d'administration : ``python -m app.cli <commande>``."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .accounts import AccountError, create_teacher, link_url
from .auth import purge_expired_sessions
from .challenges import sync_challenges
from .config import get_settings
from .db import make_engine, make_sessionmaker


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync-challenges", help="met à jour la base depuis les fichiers de challs/")
    p.add_argument("--challs", type=Path, help="dossier des challenges (défaut : ATELIER_CHALLS_DIR)")
    p = sub.add_parser("create-teacher", help="crée (ou promeut) un enseignant et affiche son lien d'activation")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    sub.add_parser("purge-sessions", help="supprime les sessions expirées")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    settings = get_settings()
    engine = make_engine(settings.database_url)
    with make_sessionmaker(engine)() as session:
        if args.cmd == "sync-challenges":
            result = sync_challenges(session, args.challs or settings.challs_dir)
            print(result.summary())
            for err in result.errors:
                print("  ERREUR", err, file=sys.stderr)
            return 1 if result.errors else 0

        if args.cmd == "create-teacher":
            try:
                user, token = create_teacher(session, args.email, args.name, settings)
                session.commit()
            except AccountError as exc:
                print(f"ERREUR : {exc}", file=sys.stderr)
                return 1
            base = settings.public_url or "http://127.0.0.1:8000"
            if not settings.public_url:
                print("(ATELIER_PUBLIC_URL non défini : lien construit sur http://127.0.0.1:8000)", file=sys.stderr)
            hours = settings.activation_ttl_hours if user.password_hash is None else settings.reset_ttl_hours
            print(f"Enseignant {user.email} (id {user.id}). Lien à usage unique, valable {hours} h :")
            print(link_url(base, token))
            return 0

        if args.cmd == "purge-sessions":
            n = purge_expired_sessions(session)
            session.commit()
            print(f"{n} session(s) expirée(s) supprimée(s)")
            return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
