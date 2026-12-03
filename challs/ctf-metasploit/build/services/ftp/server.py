#!/usr/bin/env python3
"""Émulation pédagogique de vsftpd 2.3.4 pour AtelierCTF (challs/ctf-metasploit).

Deux comportements, tous deux exploités tels quels par Metasploit :

1. **Connexion anonyme en lecture seule** (bannière ``220 (vsFTPd 2.3.4)``, ``USER anonymous`` + mot de passe
   quelconque, PASV/EPSV, LIST, RETR) sur le port 21. Sert le contenu de ``/srv/ftp`` : visé par
   ``auxiliary/scanner/ftp/anonymous`` puis la récupération manuelle du fichier-flag.
2. **Porte dérobée vsftpd 2.3.4** (CVE-2011-2523) : un ``USER`` contenant ``:)`` ouvre un interpréteur sur le port
   6200, visé par ``exploit/unix/ftp/vsftpd_234_backdoor``.

Ce n'est pas le binaire d'origine (ancien, pas reproductible à construire, porteur d'autres défauts sans intérêt ici) :
seuls ces deux comportements sont reproduits. Le service tourne sous l'UID ``ftp`` (le superviseur lui transmet le port
21 déjà ouvert) ; l'interpréteur de la porte dérobée hérite de cet UID et ne lit que les fichiers de ``ftp``.
"""
from __future__ import annotations

import os
import socket
import subprocess
import threading

from atelier_listen import listening_socket

FTP_PORT = 21
BACKDOOR_PORT = 6200
TRIGGER = b":)"
BACKDOOR_WINDOW_S = 30  # comme l'original : la porte dérobée ne reste ouverte qu'un court instant
FTP_ROOT = "/srv/ftp"
DATA_TIMEOUT_S = 30


# --------------------------------------------------------------------------- porte dérobée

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
    # Sans « -i » : comme la porte dérobée d'origine (dup2 du socket puis exec). Avec « -i », dash émet « can't access
    # tty » sur un pseudo-terminal absent, ce qui fait échouer la vérification du module Metasploit.
    subprocess.Popen(["/bin/sh"], stdin=fd, stdout=fd, stderr=fd, cwd=os.path.expanduser("~"),
                     start_new_session=True)
    conn.close()  # le sous-processus a sa propre copie du descripteur


# --------------------------------------------------------------------------- session FTP

def _safe_path(arg: str) -> str | None:
    """Résout un nom de fichier dans ``FTP_ROOT`` sans permettre de remonter l'arborescence."""
    name = arg.strip().lstrip("/")
    full = os.path.realpath(os.path.join(FTP_ROOT, name))
    root = os.path.realpath(FTP_ROOT)
    if full != root and not full.startswith(root + os.sep):
        return None
    return full


class Session:
    def __init__(self, conn: socket.socket) -> None:
        self.conn = conn
        self.user = ""
        self.triggered = False
        self.logged_in = False
        self.data_srv: socket.socket | None = None
        self.local_ip = conn.getsockname()[0]

    def send(self, line: str) -> None:
        self.conn.sendall((line + "\r\n").encode())

    def _open_data(self) -> int:
        self._close_data()
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", 0))
        s.listen(1)
        s.settimeout(DATA_TIMEOUT_S)
        self.data_srv = s
        return s.getsockname()[1]

    def _accept_data(self) -> socket.socket | None:
        if self.data_srv is None:
            self.send("425 Use PASV first.")
            return None
        try:
            conn, _ = self.data_srv.accept()
        except OSError:
            self.send("425 Can't open data connection.")
            return None
        finally:
            self._close_data()
        return conn

    def _close_data(self) -> None:
        if self.data_srv is not None:
            try:
                self.data_srv.close()
            except OSError:
                pass
            self.data_srv = None

    def handle(self) -> None:
        self.send("220 (vsFTPd 2.3.4)")
        buf = b""
        while True:
            chunk = self.conn.recv(4096)
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                if not self._command(raw):
                    return

    def _command(self, raw: bytes) -> bool:
        line = raw.decode("utf-8", "replace").strip("\r\n")
        cmd, _, arg = line.partition(" ")
        cmd = cmd.upper()

        if cmd == "USER":
            self.user = arg
            self.triggered = TRIGGER in raw
            self.send("331 Please specify the password.")
        elif cmd == "PASS":
            if self.triggered:
                self.send("530 Login incorrect.")
                threading.Thread(target=_spawn_backdoor_shell, daemon=True).start()
            elif self.user.lower() in ("anonymous", "ftp"):
                self.logged_in = True
                self.send("230 Login successful.")
            else:
                self.send("530 Login incorrect.")
        elif cmd == "SYST":
            self.send("215 UNIX Type: L8")
        elif cmd == "FEAT":
            self.send("211-Features:")
            self.send(" PASV")
            self.send(" EPSV")
            self.send(" UTF8")
            self.send("211 End")
        elif cmd == "TYPE":
            self.send("200 Switching to Binary mode.")
        elif cmd == "PWD":
            self.send('257 "/"')
        elif cmd == "CWD":
            self.send("250 Directory successfully changed." if self.logged_in else "530 Please login with USER and PASS.")
        elif cmd == "QUIT":
            self.send("221 Goodbye.")
            return False
        elif cmd == "NOOP":
            self.send("200 NOOP ok.")
        elif cmd == "PASV":
            if not self.logged_in:
                self.send("530 Please login with USER and PASS.")
            else:
                port = self._open_data()
                h = self.local_ip.replace(".", ",")
                self.send(f"227 Entering Passive Mode ({h},{port >> 8},{port & 0xFF}).")
        elif cmd == "EPSV":
            if not self.logged_in:
                self.send("530 Please login with USER and PASS.")
            else:
                port = self._open_data()
                self.send(f"229 Entering Extended Passive Mode (|||{port}|).")
        elif cmd in ("LIST", "NLST"):
            self._do_list(cmd == "NLST")
        elif cmd == "RETR":
            self._do_retr(arg)
        elif cmd in ("MODE", "STRU", "OPTS", "REST"):
            self.send("200 OK.")
        else:
            self.send("502 Command not implemented.")
        return True

    def _do_list(self, names_only: bool) -> None:
        if not self.logged_in:
            self.send("530 Please login with USER and PASS.")
            return
        self.send("150 Here comes the directory listing.")
        data = self._accept_data()
        if data is None:
            return
        with data:
            try:
                for name in sorted(os.listdir(FTP_ROOT)):
                    path = os.path.join(FTP_ROOT, name)
                    if names_only:
                        data.sendall((name + "\r\n").encode())
                    else:
                        size = os.path.getsize(path)
                        data.sendall(f"-rw-r--r-- 1 ftp ftp {size:>12} Jan  1 00:00 {name}\r\n".encode())
            except OSError:
                pass
        self.send("226 Directory send OK.")

    def _do_retr(self, arg: str) -> None:
        if not self.logged_in:
            self.send("530 Please login with USER and PASS.")
            return
        path = _safe_path(arg)
        if path is None or not os.path.isfile(path):
            self.send("550 Failed to open file.")
            return
        try:
            f = open(path, "rb")
        except OSError:
            self.send("550 Failed to open file.")
            return
        self.send("150 Opening BINARY mode data connection.")
        data = self._accept_data()
        if data is None:
            f.close()
            return
        with f, data:
            try:
                while True:
                    block = f.read(8192)
                    if not block:
                        break
                    data.sendall(block)
            except OSError:
                pass
        self.send("226 Transfer complete.")


def _handle_client(conn: socket.socket) -> None:
    s = Session(conn)
    try:
        s.handle()
    except OSError:
        pass
    finally:
        s._close_data()
        try:
            conn.close()
        except OSError:
            pass


def main() -> None:
    srv = listening_socket(FTP_PORT)
    print(f"[ftp] vsFTPd 2.3.4 (émulé) en écoute sur {FTP_PORT}, uid {os.getuid()}", flush=True)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=_handle_client, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
