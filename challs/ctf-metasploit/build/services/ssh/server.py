#!/usr/bin/env python3
"""Point d'identification SSH : bannière ``OpenSSH_7.2p2`` seulement, aucune authentification.

Suffit à ``nmap -sV`` et à ``auxiliary/scanner/ssh/ssh_version``, qui ne lisent que la ligne d'identification.
"""
import os
import socket
import threading

from atelier_listen import listening_socket

PORT = 22
BANNER = b"SSH-2.0-OpenSSH_7.2p2 Ubuntu-4ubuntu2.10\r\n"


def handle(c: socket.socket) -> None:
    with c:
        try:
            c.sendall(BANNER)
            c.settimeout(5)
            c.recv(1024)  # identification du client, puis fermeture
        except OSError:
            pass


def main() -> None:
    srv = listening_socket(PORT)
    print(f"[ssh] bannière OpenSSH 7.2p2 sur {PORT}, uid {os.getuid()}", flush=True)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()


if __name__ == "__main__":
    main()
