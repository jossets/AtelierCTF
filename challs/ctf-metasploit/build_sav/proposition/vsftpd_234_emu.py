#!/usr/bin/env python3
"""Émulation pédagogique de la porte dérobée vsftpd 2.3.4 (CVE-2011-2523) pour AtelierCTF (challs/ctf-metasploit).

Ce n'est pas le binaire vsftpd 2.3.4 d'origine : celui-ci est ancien, pas toujours reproductible à construire, et
comporte d'autres défauts qui n'ont rien à faire dans ce conteneur isolé. Seul le comportement exploité par le module
Metasploit ``exploit/unix/ftp/vsftpd_234_backdoor`` est reproduit :

1. le service répond sur le port 21 avec la bannière ``220 (vsFTPd 2.3.4)`` ;
2. si le nom d'utilisateur envoyé (``USER ...``) contient ``:)`` (le déclencheur historique de la porte dérobée), un
   interpréteur de commandes est ouvert sur le port 6200, quelques secondes, pour qui s'y connecte en premier.

Le conteneur ne tourne jamais en mode privilégié, sans capacité additionnelle, sans volume ni accès au réseau de l'hôte
(imposé par l'agent, docs/specs.md §6.3) : le shell obtenu reste confiné à ce seul conteneur.
"""
from __future__ import annotations

import os
import pwd
import socket
import subprocess
import threading

FTP_PORT = 21
BACKDOOR_PORT = 6200
TRIGGER = b":)"
BACKDOOR_WINDOW_S = 30  # comme l'original : la porte dérobée ne reste ouverte qu'un court instant après USER
SHELL_USER = "ftp"       # utilisateur sans privilège auquel le shell de la porte dérobée est confié


def _drop_privileges() -> None:
    """Abandonne les privilèges du processus parent (root) avant d'exécuter le shell : sans ``setgroups([])``, les
    groupes secondaires du parent (dont root) restent attachés même après ``setuid``."""
    pw = pwd.getpwnam(SHELL_USER)
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)


def _spawn_backdoor_shell() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("0.0.0.0", BACKDOOR_PORT))
        srv.listen(1)
        srv.settimeout(BACKDOOR_WINDOW_S)
        conn, _ = srv.accept()
    except OSError:
        return
    finally:
        srv.close()
    fd = conn.fileno()
    # Sans « -i » : comme la porte dérobée d'origine (dup2 du socket puis exec), qui ne passe pas par un shell
    # interactif. Avec « -i », dash/sh émet « can't access tty : job control turned off » sur un pseudo-terminal
    # absent, ce qui fait échouer la vérification du module Metasploit (il n'attend qu'une invite propre).
    subprocess.Popen(["/bin/sh"], stdin=fd, stdout=fd, stderr=fd, preexec_fn=_drop_privileges,
                     cwd=pwd.getpwnam(SHELL_USER).pw_dir)
    # Le sous-processus a dupliqué le descripteur : on garde la connexion ouverte sans la fermer ici.


def _handle_client(conn: socket.socket) -> None:
    with conn:
        try:
            conn.sendall(b"220 (vsFTPd 2.3.4)\r\n")
            user = conn.recv(1024)
            triggered = TRIGGER in user
            conn.sendall(b"331 Please specify the password.\r\n")
            conn.recv(1024)  # PASS ...
            conn.sendall(b"530 Login incorrect.\r\n")
        except OSError:
            return
    if triggered:
        threading.Thread(target=_spawn_backdoor_shell, daemon=True).start()


def main() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", FTP_PORT))
    srv.listen(50)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=_handle_client, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
