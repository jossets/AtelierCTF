"""Récupère le socket d'écoute préparé par le superviseur.

Le superviseur (root) ouvre les ports canoniques (21, 22, 80…) puis lance chaque service sous un UID sans privilège en
lui transmettant le descripteur déjà en écoute : ``ATELIER_LISTEN_FDS="21:3,6200:4"``. Sans cette variable (lancement
manuel, tests), le service ouvre le port lui-même, ce qui demande root pour un port < 1024.
"""
from __future__ import annotations

import os
import socket


def listening_socket(port: int, backlog: int = 64) -> socket.socket:
    for item in os.environ.get("ATELIER_LISTEN_FDS", "").split(","):
        p, _, fd = item.partition(":")
        if p and fd and int(p) == port:
            return socket.socket(fileno=int(fd))
    return socket.create_server(("0.0.0.0", port), backlog=backlog)
