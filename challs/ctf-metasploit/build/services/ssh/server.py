#!/usr/bin/env python3
"""Point d'identification SSH : se présente comme ``OpenSSH 7.2p2``, refuse toute authentification.

``nmap -sV`` ne lit que la ligne d'identification, mais ``auxiliary/scanner/ssh/ssh_version`` (Metasploit 6.4) mène un
véritable échange de clés avant d'afficher la version : paramiko assure ce protocole. Aucun shell, aucun compte.
"""
import logging
import os
import socket
import threading

import paramiko

from atelier_listen import listening_socket

PORT = 22
IDENT = "SSH-2.0-OpenSSH_7.2p2 Ubuntu-4ubuntu2.10"
MAX_CLIENTS = 20          # un balayage ne doit pas épuiser les processus du conteneur
SESSION_SECONDS = 20

slots = threading.BoundedSemaphore(MAX_CLIENTS)


class Refuse(paramiko.ServerInterface):
    def get_allowed_auths(self, username):
        return "password"

    def check_auth_password(self, username, password):
        return paramiko.AUTH_FAILED


def handle(c: socket.socket, host_key: paramiko.PKey) -> None:
    transport = None
    try:
        c.settimeout(SESSION_SECONDS)
        transport = paramiko.Transport(c)
        transport.local_version = IDENT
        transport.add_server_key(host_key)
        transport.start_server(server=Refuse())
        transport.join(SESSION_SECONDS)
    except Exception:  # noqa: BLE001 - sondes incomplètes (nmap, bannière seule) : rien à signaler
        pass
    finally:
        if transport is not None:
            transport.close()
        c.close()
        slots.release()


def main() -> None:
    logging.getLogger("paramiko").addHandler(logging.NullHandler())
    host_key = paramiko.RSAKey.generate(2048)   # en mémoire : rien n'est écrit, la racine est en lecture seule
    srv = listening_socket(PORT)
    print(f"[ssh] OpenSSH 7.2p2 (émulé) sur {PORT}, uid {os.getuid()}", flush=True)
    while True:
        c, _ = srv.accept()
        if not slots.acquire(blocking=False):
            c.close()
            continue
        threading.Thread(target=handle, args=(c, host_key), daemon=True).start()


if __name__ == "__main__":
    main()
