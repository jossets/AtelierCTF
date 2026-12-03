"""Déploiement d'AtelierCTF sur un hôte, depuis le PC de développement, par SSH (docs/specs.md §10).

    python deploy/deploy.py [--site yoloctf] COMMANDE

Commandes, dans l'ordre d'une première installation :
    setup                 prépare l'hôte (Docker, pare-feu, sysctl, sauvegardes) : deploy/host/setup-host.sh
    env [--ovh] [--acme staging|prod]
                          crée /opt/atelierctf/.env sur l'hôte (secrets générés SUR l'hôte, jamais affichés) ;
                          --ovh y recopie deploy/creds/ovh.env (clés API OVH pour le certificat wildcard)
    images [--only N ..]  construit les images en local et envoie celles qui manquent (docker save | ssh docker load)
    up                    envoie la configuration et challs/, puis docker compose up -d
    sync                  envoie seulement challs/ et réindexe les challenges (sans redémarrer)
    status | logs [service] [--tail N]
    create-teacher --email E --name N
                          crée un enseignant et affiche son lien d'activation

Les secrets ne passent jamais par la ligne de commande : ils sont générés sur l'hôte ou envoyés sur l'entrée standard.
"""
from __future__ import annotations

import argparse
import io
import json
import shlex
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import yaml

DEPLOY = Path(__file__).resolve().parent
REPO = DEPLOY.parent
ROOT = "/opt/atelierctf"
ACME = {
    "prod": "https://acme-v02.api.letsencrypt.org/directory",
    "staging": "https://acme-staging-v02.api.letsencrypt.org/directory",
}
OVH_KEYS = ("OVH_ENDPOINT", "OVH_APPLICATION_KEY", "OVH_APPLICATION_SECRET", "OVH_CONSUMER_KEY")

sys.path.insert(0, str(REPO / "tools/push_images"))


# ---------------------------------------------------------------------------------------------------------------- site

def load_site(name: str) -> dict:
    site = yaml.safe_load((DEPLOY / "sites" / f"{name}.yml").read_text(encoding="utf-8"))
    servers = yaml.safe_load((DEPLOY / "servers.yml").read_text(encoding="utf-8"))["Servers"]
    for item in servers:
        # Accepte « - nom: {host: …} » comme « - nom:\n  host: … » (clés au même niveau que le nom).
        if site["server"] in item:
            entry = item[site["server"]] or {k: v for k, v in item.items() if k != site["server"]}
            break
    else:
        sys.exit(f"serveur {site['server']!r} absent de deploy/servers.yml")
    site["user"] = str(entry["user"]).strip()
    site["key"] = (DEPLOY / str(entry["creds"]).strip()).resolve()
    site.setdefault("address", entry["host"])
    return site


def ssh_base(site: dict) -> list[str]:
    return ["ssh", "-i", str(site["key"]), "-o", "IdentitiesOnly=yes",
            "-o", f"UserKnownHostsFile={DEPLOY / 'creds' / 'known_hosts'}", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", f"{site['user']}@{site['address']}"]


def remote(site: dict, cmd: str, *, stdin: bytes | None = None, check: bool = True, capture: bool = False):
    r = subprocess.run([*ssh_base(site), cmd], input=stdin, capture_output=capture)
    if check and r.returncode:
        sys.exit(f"échec sur l'hôte ({r.returncode}) : {cmd.splitlines()[0][:120]}")
    return r


def compose(site: dict, args: str, **kw):
    return remote(site, f"cd {ROOT} && sudo docker compose {args}", **kw)


def lf(path: Path) -> bytes:
    """Fichier texte en fins de ligne LF (le dépôt est édité sous Windows)."""
    return path.read_bytes().replace(b"\r\n", b"\n")


# --------------------------------------------------------------------------------------------------------- remote .env

# Exécuté sur l'hôte par « sudo python3 - » : met à jour .env sans jamais afficher les valeurs.
ENV_SCRIPT = r'''
import json, os, secrets, sys
path = "/opt/atelierctf/.env"
req = json.loads(REQ)
cur = {}
if os.path.exists(path):
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            cur[k] = v
changed = []
for k, v in req["set"].items():
    if "\n" in v or "$" in v:
        sys.exit("valeur invalide pour " + k)
for k in req["generate"]:
    if not cur.get(k):
        cur[k] = secrets.token_urlsafe(36)
        changed.append(k)
for k, v in req["set"].items():
    if cur.get(k) != v:
        cur[k] = v
        changed.append(k)
if req.get("reset_acme_if") and req["reset_acme_if"] in changed:
    open("/opt/atelierctf/traefik/acme/acme.json", "w").close()
    os.chmod("/opt/atelierctf/traefik/acme/acme.json", 0o600)
    print("acme.json vidé (changement d'autorité de certification)")
tmp = path + ".tmp"
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write("# Généré par deploy/deploy.py. Secrets : ne pas copier hors de l'hôte.\n")
    for k in sorted(cur):
        f.write(f"{k}={cur[k]}\n")
os.replace(tmp, path)
print("modifié :", ", ".join(changed) or "rien")
print("présent :", ", ".join(sorted(k for k, v in cur.items() if v)))
'''


def update_env(site: dict, values: dict[str, str], generate=(), reset_acme_if: str | None = None) -> None:
    req = json.dumps({"set": values, "generate": list(generate), "reset_acme_if": reset_acme_if})
    script = f"REQ = {req!r}\n" + ENV_SCRIPT
    remote(site, "sudo python3 -", stdin=script.encode())


def read_ovh_env() -> dict[str, str]:
    path = DEPLOY / "creds" / "ovh.env"
    if not path.exists():
        sys.exit(f"{path} absent : voir deploy/README.md (création des clés API OVH)")
    vals = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    missing = [k for k in OVH_KEYS if not vals.get(k)]
    if missing:
        sys.exit(f"ovh.env incomplet : {', '.join(missing)}")
    return {k: vals[k] for k in OVH_KEYS}


# ------------------------------------------------------------------------------------------------------------- upload

def _tar(entries: list[tuple[str, bytes | Path]]) -> bytes:
    """Archive tar.gz : fichiers en root, 644/755 (le conteneur web lit challs/ sous un utilisateur non privilégié)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tar:
        for name, src in entries:
            if isinstance(src, Path) and src.is_dir():
                for p in sorted(src.rglob("*")):
                    if p.is_file() and "__pycache__" not in p.parts:
                        _add(tar, f"{name}/{p.relative_to(src).as_posix()}", p.read_bytes())
            else:
                _add(tar, name, src if isinstance(src, bytes) else src.read_bytes())
    return buf.getvalue()


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.uid, info.gid, info.uname, info.gname = len(data), 0o644, 0, 0, "root", "root"
    info.mtime = int(time.time())
    if name.endswith(".sh"):
        info.mode = 0o755
    tar.addfile(info, io.BytesIO(data))


def upload_config(site: dict) -> None:
    dyn = lf(DEPLOY / "prod/traefik/dynamic/atelier.yml.tmpl").decode()
    dyn = dyn.replace("__PLATFORM_HOST__", site["platform_host"]).replace("__LAB_DOMAIN__", site["lab_domain"])
    data = _tar([("docker-compose.yml", lf(DEPLOY / "prod/docker-compose.yml")),
                 ("traefik/dynamic/atelier.yml", dyn.encode())])
    remote(site, f"sudo tar -xzf - --no-same-owner -C {ROOT}", stdin=data)
    print("  configuration envoyée")


WEB_UID = "10001"   # utilisateur du conteneur web (platform/web/Dockerfile) : il écrit dans challs/ et edits/ (éditeur web)


def pending_edits(site: dict) -> list[str]:
    """Fichiers modifiés depuis l'éditeur web et pas encore annulés (copies d'origine dans edits/baseline)."""
    r = remote(site, f"sudo find {ROOT}/edits/baseline -type f 2>/dev/null | head -30", check=False, capture=True)
    return [l.removeprefix(f"{ROOT}/edits/baseline/") for l in r.stdout.decode().split() if l]


def upload_challs(site: dict, force: bool = False) -> None:
    # L'envoi remplace challs/ (rsync --delete) : il écraserait les modifications faites depuis l'éditeur web.
    pending = pending_edits(site)
    if pending and not force:
        listing = "".join(f"\n  {name}" for name in pending)
        sys.exit("Des modifications faites dans l'éditeur web ne sont pas encore récupérées :" + listing
                 + "\nTéléchargez le patch (/teacher/challs), appliquez-le sur le dépôt, puis annulez les modifications "
                 "locales. Ou relancez avec --force pour les écraser.")
    data = _tar([("challs", REPO / "challs")])
    print(f"  challs/ : {len(data) / 1e6:.1f} Mo compressés", flush=True)
    stage = f"{ROOT}/.incoming"
    remote(site, f"sudo rm -rf {stage} && sudo mkdir -p {stage} && sudo tar -xzf - --no-same-owner -C {stage} "
                 f"&& sudo rsync -a --delete --chown={WEB_UID}:{WEB_UID} --chmod=D755,F644 {stage}/challs/ {ROOT}/challs/ "
                 f"&& sudo rm -rf {stage} && sudo install -d -m 0750 -o {WEB_UID} -g {WEB_UID} {ROOT}/edits"
                 + (f" && sudo rm -rf {ROOT}/edits/baseline" if pending else ""),
           stdin=data)


# ------------------------------------------------------------------------------------------------------------ commands

def cmd_setup(site, args):
    remote(site, "sudo bash -s", stdin=lf(DEPLOY / "host/setup-host.sh"))


def cmd_env(site, args):
    values = {"ATELIER_PLATFORM_HOST": site["platform_host"], "ATELIER_LAB_DOMAIN": site["lab_domain"],
              "ATELIER_HOST_NAME": site.get("host_name", "lab01")}
    if args.acme:
        values["ACME_CA_SERVER"] = ACME[args.acme]
    if args.ovh:
        values.update(read_ovh_env())
    update_env(site, values, generate=("POSTGRES_PASSWORD", "ATELIER_SECRET_KEY", "ATELIER_AGENT_TOKEN"),
               reset_acme_if="ACME_CA_SERVER")


def cmd_images(site, args):
    import push_images
    refs = push_images.build_and_push(ssh_base(site), args.only)
    tags = {}
    for name, var in (("atelier/web", "ATELIER_WEB_TAG"), ("atelier/agent", "ATELIER_AGENT_TAG")):
        if name in refs:
            tags[var] = refs[name].split(":", 1)[1]
    if tags:
        update_env(site, tags)
        print("  tags enregistrés dans .env (appliqués au prochain « up »)")


def cmd_up(site, args):
    upload_config(site)
    upload_challs(site, args.force)
    compose(site, "config --quiet")
    compose(site, "up -d --remove-orphans")
    compose(site, "ps")


def cmd_sync(site, args):
    upload_challs(site, args.force)
    compose(site, "exec -T web python -m app.cli sync-challenges", check=False)


def cmd_status(site, args):
    compose(site, "ps")
    remote(site, "sudo ufw status | head -12; df -h / | tail -1; free -h | head -2; "
                 "sudo docker ps -q | wc -l | xargs echo conteneurs:", check=False)


def cmd_logs(site, args):
    compose(site, f"logs --tail {int(args.tail)} {shlex.quote(args.service) if args.service else ''}", check=False)


def cmd_create_teacher(site, args):
    compose(site, "exec -T web python -m app.cli create-teacher "
                  f"--email {shlex.quote(args.email)} --name {shlex.quote(args.name)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", default="yoloctf", help="fichier deploy/sites/<site>.yml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    p = sub.add_parser("env")
    p.add_argument("--ovh", action="store_true", help="recopie deploy/creds/ovh.env dans le .env de l'hôte")
    p.add_argument("--acme", choices=sorted(ACME), help="autorité ACME (staging pour les essais : pas de limite)")
    p = sub.add_parser("images")
    p.add_argument("--only", nargs="+")
    for name in ("up", "sync"):
        p = sub.add_parser(name)
        p.add_argument("--force", action="store_true", help="écrase les modifications de l'éditeur web non récupérées")
    sub.add_parser("status")
    p = sub.add_parser("logs")
    p.add_argument("service", nargs="?")
    p.add_argument("--tail", default=100)
    p = sub.add_parser("create-teacher")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    site = load_site(args.site)
    globals()["cmd_" + args.cmd.replace("-", "_")](site, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
