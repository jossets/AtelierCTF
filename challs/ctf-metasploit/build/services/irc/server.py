#!/usr/bin/env python3
"""Émulation pédagogique d'UnrealIRCd 3.2.8.1 pour AtelierCTF (challs/ctf-metasploit).

Deux comportements, exploités tels quels par Metasploit :

1. **Identification / reconnaissance** : bannière, enregistrement NICK/USER, réponse à ``VERSION``
   (``Unreal3.2.8.1``). Visé par ``nmap -sV`` et la reconnaissance IRC manuelle.
2. **Porte dérobée UnrealIRCd 3.2.8.1** : toute ligne commençant par ``AB;`` voit son reste exécuté via
   ``/bin/sh -c``. Visé par ``exploit/unix/irc/unreal_ircd_3281_backdoor``. L'exécution a lieu sous l'UID ``irc`` :
   l'interpréteur obtenu ne lit que les fichiers de ``irc``.

Ce n'est pas le binaire d'origine : seuls ces comportements sont reproduits, strictement dans le conteneur isolé.
"""
from __future__ import annotations

import os
import socket
import subprocess
import threading

from atelier_listen import listening_socket

PORT = 6667
SERVER = "irc.atelier.local"
VERSION = "Unreal3.2.8.1"
BACKDOOR_PREFIX = b"AB;"


def _run_backdoor(command: str) -> None:
    """Exécute la charge utile de la porte dérobée sous l'UID du service (``irc``), détachée du service."""
    try:
        subprocess.Popen(["/bin/sh", "-c", command], cwd=os.path.expanduser("~"), start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def handle(c: socket.socket) -> None:
    nick = "*"

    def send(line: str) -> None:
        c.sendall((line + "\r\n").encode())

    with c:
        try:
            send(f":{SERVER} NOTICE AUTH :*** Looking up your hostname...")
            send(f":{SERVER} NOTICE AUTH :*** Couldn't resolve your hostname; using your IP address instead")
            buf = b""
            while True:
                data = c.recv(2048)
                if not data:
                    return
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    # La porte dérobée agit sur les octets bruts, sans enregistrement IRC préalable.
                    if raw.strip(b"\r\n").startswith(BACKDOOR_PREFIX):
                        _run_backdoor(raw.strip(b"\r\n")[len(BACKDOOR_PREFIX):].decode("utf-8", "replace"))
                        continue
                    line = raw.decode("utf-8", "replace").strip("\r\n")
                    cmd, _, arg = line.partition(" ")
                    cmd = cmd.upper()
                    if cmd == "NICK" and arg:
                        nick = arg.split()[0]
                        send(f":{SERVER} 001 {nick} :Welcome to the AtelierCTF IRC Network {nick}")
                        send(f":{SERVER} 002 {nick} :Your host is {SERVER}, running version {VERSION}")
                        send(f":{SERVER} 004 {nick} {SERVER} {VERSION} iowghraAsORTVSxNCWqBzvdHtGp "
                             "lvhopsmntikrRcaqOALQbSeIKVfMCuzNTGj")
                    elif cmd == "VERSION":
                        send(f":{SERVER} 351 {nick} {VERSION}. {SERVER} :AtelierCTF")
                    elif cmd == "PING":
                        send(f":{SERVER} PONG {SERVER} :{arg.lstrip(':')}")
                    elif cmd == "USER":
                        pass
                    elif cmd == "QUIT":
                        return
        except OSError:
            return


def main() -> None:
    srv = listening_socket(PORT)
    print(f"[irc] {VERSION} (émulé) sur {PORT}, uid {os.getuid()}", flush=True)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()


if __name__ == "__main__":
    main()
