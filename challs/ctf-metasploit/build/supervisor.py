#!/usr/bin/env python3
"""Superviseur de la cible ctf-metasploit-lab (lancé en root par tini).

1. Plante les flags reçus de l'agent (voir ``plant_flags``), puis les retire de l'environnement : les services ne
   reçoivent qu'un environnement minimal, construit ici, qui ne contient aucun flag.
2. Ouvre en root les ports canoniques des services (21, 22, 80, 6667) pour un ``nmap`` réaliste.
3. Démarre MariaDB, puis chaque service sous son UID dédié (``ftp``, ``ssh``, ``www``, ``irc``), sans groupe
   secondaire, en lui transmettant son socket d'écoute déjà ouvert : aucun service ne tourne en root, et un
   interpréteur obtenu par une porte dérobée hérite de l'UID du service, pas de celui du superviseur.
4. Relance un service qui s'arrête (un étudiant qui tue le processus de son service depuis son shell ne casse pas sa
   cible), et arrête proprement tout le monde sur SIGTERM.
"""
from __future__ import annotations

import json
import os
import pwd
import re
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field

SERVICES_DIR = "/opt/services"
MARIADB = ["/usr/sbin/mariadbd"]  # configuration : /etc/mysql/mariadb.conf.d/99-atelier.cnf
MYSQL_SEED = "/opt/mysql-seed"
MYSQL_DATADIR = "/var/lib/mysql"
FTP_SEED = "/opt/ftp-seed"
FTP_ROOT = "/srv/ftp"
HTTP_SEED = "/opt/http-seed/hidden"
HTTP_HIDDEN = "/var/www/html/hidden"


def log(msg: str) -> None:
    print(f"[supervisor] {msg}", flush=True)


@dataclass
class Service:
    name: str
    user: str
    argv: list[str]
    ports: list[int] = field(default_factory=list)
    sockets: list[socket.socket] = field(default_factory=list)
    proc: subprocess.Popen | None = None
    backoff: float = 1.0
    next_start: float = 0.0

    def bind(self) -> None:
        for port in self.ports:
            s = socket.create_server(("0.0.0.0", port), backlog=64)
            s.set_inheritable(True)
            self.sockets.append(s)

    def env(self) -> dict[str, str]:
        pw = pwd.getpwnam(self.user)
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": pw.pw_dir, "USER": self.user, "LOGNAME": self.user,
               "SHELL": "/bin/sh", "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONPATH": f"{SERVICES_DIR}/lib"}
        if self.sockets:
            env["ATELIER_LISTEN_FDS"] = ",".join(f"{p}:{s.fileno()}" for p, s in zip(self.ports, self.sockets))
        return env

    def start(self) -> None:
        pw = pwd.getpwnam(self.user)
        self.proc = subprocess.Popen(
            self.argv, env=self.env(), cwd=pw.pw_dir, user=pw.pw_uid, group=pw.pw_gid, extra_groups=[],
            umask=0o077, pass_fds=[s.fileno() for s in self.sockets], start_new_session=True,
            stdin=subprocess.DEVNULL)
        log(f"{self.name} démarré (pid {self.proc.pid}, uid {pw.pw_uid} {self.user})")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


SERVICES = [
    Service("mariadb", "mysql", MARIADB),
    Service("ftp", "ftp", ["python3", f"{SERVICES_DIR}/ftp/server.py"], [21]),
    Service("ssh", "ssh", ["python3", f"{SERVICES_DIR}/ssh/server.py"], [22]),
    Service("http", "www", ["python3", f"{SERVICES_DIR}/http/server.py"], [80]),
    Service("irc", "irc", ["python3", f"{SERVICES_DIR}/irc/server.py"], [6667]),
]


# --------------------------------------------------------------------------- flags

def write_owned(path: str, content: str, user: str, mode: int = 0o400) -> None:
    """Écrit un fichier lisible par le seul utilisateur ``user`` (créé avec le bon mode, sans fenêtre de lecture)."""
    pw = pwd.getpwnam(user)
    if os.path.lexists(path):
        os.unlink(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content.rstrip("\n") + "\n")
    os.chown(path, pw.pw_uid, pw.pw_gid)
    os.chmod(path, mode)


def seed_dir(seed: str, dest: str, user: str, file_mode: int = 0o644) -> None:
    """Recopie un modèle (lecture seule, dans l'image) vers un dossier tmpfs vide au démarrage (cible ``read_only``)."""
    import shutil
    pw = pwd.getpwnam(user)
    for entry in os.listdir(seed):
        dst = os.path.join(dest, entry)
        if not os.path.lexists(dst):
            shutil.copy2(os.path.join(seed, entry), dst)
            os.chown(dst, pw.pw_uid, pw.pw_gid)
            os.chmod(dst, file_mode)
    os.chown(dest, pw.pw_uid, pw.pw_gid)
    os.chmod(dest, 0o755)


VSFTPD_ID = "ctf-metasploit-vsftpd-234"   # challenge historique : id et préfixe figés
SQL_ID = "ctf-metasploit-mysql"
# Emplacement de chaque capture, par id de challenge (les challenge.yml du jeu doivent reprendre ces id).
# Un fichier est lisible par le seul UID du service qui doit le servir ou dont le shell doit le lire.
FILE_SLOTS = {
    "ctf-metasploit-ftp-anonymous": (os.path.join(FTP_ROOT, "flag.txt"), "ftp"),     # RETR anonyme (émulateur, uid ftp)
    VSFTPD_ID: ("/home/ftp/flag.txt", "ftp"),                                         # shell vsftpd (:) → 6200)
    "ctf-metasploit-http-hidden": (os.path.join(HTTP_HIDDEN, "flag.txt"), "www"),     # listing /hidden/ (uid www)
    "ctf-metasploit-unrealircd": ("/home/irc/flag.txt", "irc"),                       # shell UnrealIRCd (AB;)
}
# SQL_ID : ligne ('flag', …) de boutique.secrets, insérée après le démarrage de MariaDB (voir plant_sql_flag).
NOT_CONFIGURED = "flag_non_configure_pour_ce_challenge"
_FLAG_RE = re.compile(r"[A-Za-z0-9_.:{}-]{1,300}")   # exclut guillemets, espaces, fins de ligne : sûr en SQL et en fichier


def read_flags() -> dict[str, str]:
    """Flags reçus de la plateforme : ``ATELIER_FLAGS`` (JSON ``{challenge_id: flag}``), sinon ``FLAG`` seul.

    Les valeurs sont **placées**, jamais fabriquées ici (le secret de la plateforme n'entre pas dans le conteneur).
    Sans ``ATELIER_FLAGS`` (ancien set.yml, test local), ``FLAG`` ne va qu'à la capture vsftpd, son challenge
    d'origine : le planter partout rendrait ce flag lisible par FTP anonyme, sans exploitation.
    Aucun flag n'est journalisé, seulement des id.
    """
    raw = os.environ.get("ATELIER_FLAGS")
    if raw is None:
        received = {VSFTPD_ID: os.environ["FLAG"]} if os.environ.get("FLAG") else {}
    else:
        try:
            received = json.loads(raw)
            if not isinstance(received, dict):
                raise ValueError("objet JSON attendu")
        except ValueError as exc:
            log(f"ATELIER_FLAGS illisible ({type(exc).__name__}) : aucun flag planté")
            received = {}
    flags = {}
    for cid, value in received.items():
        if cid not in FILE_SLOTS and cid != SQL_ID:
            log(f"flag ignoré : challenge inconnu de l'image ({str(cid)[:80]!r})")
        elif not isinstance(value, str) or not _FLAG_RE.fullmatch(value):
            log(f"flag ignoré : valeur invalide pour {cid}")
        else:
            flags[cid] = value
    missing = sorted((set(FILE_SLOTS) | {SQL_ID}) - set(flags))
    if missing:
        log(f"captures sans flag (valeur de remplacement) : {', '.join(missing)}")
    return flags


def plant_flags() -> str:
    """Plante les fichiers-flag, chacun lisible par le seul UID de son service, puis efface l'environnement.

    Renvoie le flag de la table MySQL, inséré plus tard (MariaDB doit tourner) : il ne reste que dans la mémoire
    du superviseur (root).
    """
    flags = read_flags()
    for var in ("FLAG", "ATELIER_FLAGS"):
        os.environ.pop(var, None)   # les sous-processus (services, client mariadb) héritent de os.environ
    seed_dir(FTP_SEED, FTP_ROOT, "ftp")
    seed_dir(HTTP_SEED, HTTP_HIDDEN, "www")
    for cid, (path, user) in FILE_SLOTS.items():
        write_owned(path, flags.get(cid, NOT_CONFIGURED), user)
    return flags.get(SQL_ID, NOT_CONFIGURED)


def plant_sql_flag(value: str) -> bool:
    """Insère le flag dans ``boutique.secrets`` (lisible par le compte faible ``admin``), via root en socket local.

    La requête passe par l'entrée standard, pas par la ligne de commande (``/proc/<pid>/cmdline`` est lisible
    par tous). La valeur a été validée par ``_FLAG_RE`` : aucun guillemet possible.
    """
    if not _FLAG_RE.fullmatch(value):
        raise ValueError("flag invalide")
    sql = ("REPLACE INTO boutique.secrets (nom, valeur) VALUES "
           f"('flag', '{value}'), ('api_key_paiement', 'sk_test_0000_ceci_n_est_pas_un_flag');\n")
    r = subprocess.run(["mariadb", "--protocol=socket", "-u", "root"], input=sql, text=True,
                       capture_output=True, timeout=30)
    if r.returncode != 0:
        log(f"insertion du flag MySQL impossible (code {r.returncode}) : {r.stderr.strip()[:200]}")
        return False
    return True


# --------------------------------------------------------------------------- MariaDB

def seed_datadir() -> None:
    """Recopie la base pré-construite dans le datadir (tmpfs vide à chaque démarrage, cible en ``read_only``)."""
    import shutil
    pw = pwd.getpwnam("mysql")
    if os.path.exists(os.path.join(MYSQL_DATADIR, "mysql")):
        return  # datadir déjà peuplé (lancement sans read_only / sans tmpfs)
    for entry in os.listdir(MYSQL_SEED):
        src, dst = os.path.join(MYSQL_SEED, entry), os.path.join(MYSQL_DATADIR, entry)
        shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy2(src, dst)
    for root, dirs, files in os.walk(MYSQL_DATADIR):
        for n in dirs + files:
            os.chown(os.path.join(root, n), pw.pw_uid, pw.pw_gid)
    os.chown(MYSQL_DATADIR, pw.pw_uid, pw.pw_gid)
    os.chmod(MYSQL_DATADIR, 0o700)


def wait_mariadb(timeout: float = 60) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = subprocess.run(["mariadb-admin", "--protocol=socket", "ping"], capture_output=True)
        if r.returncode == 0:
            return True
        time.sleep(0.5)
    return False


# --------------------------------------------------------------------------- boucle principale

stopping = False


def on_term(signum, _frame) -> None:
    global stopping
    stopping = True


def main() -> int:
    if os.geteuid() != 0:
        log("doit être lancé en root (ouverture des ports < 1024, changement d'UID)")
        return 1
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    seed_datadir()
    sql_flag = plant_flags()
    for svc in SERVICES:
        svc.bind()

    # Le flag SQL est inséré avant le démarrage des autres services : aucun processus d'étudiant n'existe encore.
    SERVICES[0].start()
    if not wait_mariadb():
        log("MariaDB ne répond pas : les autres services démarrent quand même")
    elif plant_sql_flag(sql_flag):
        log("flag MySQL inséré")
    del sql_flag

    for svc in SERVICES[1:]:
        svc.start()

    while not stopping:
        now = time.monotonic()
        for svc in SERVICES:
            if svc.proc is None:
                if now >= svc.next_start:
                    svc.start()
                continue
            code = svc.proc.poll()
            if code is None:
                if now - svc.next_start > 60:
                    svc.backoff = 1.0  # service stable depuis une minute : délai de relance remis à zéro
                continue
            log(f"{svc.name} arrêté (code {code}), relance dans {svc.backoff:.0f} s")
            svc.proc = None
            svc.next_start = now + svc.backoff
            svc.backoff = min(svc.backoff * 2, 30)
        time.sleep(0.5)

    log("arrêt des services")
    for svc in SERVICES:
        svc.stop()
    deadline = time.monotonic() + 10
    for svc in SERVICES:
        if svc.proc:
            try:
                svc.proc.wait(max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                os.killpg(svc.proc.pid, signal.SIGKILL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
