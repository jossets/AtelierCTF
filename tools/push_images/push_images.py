"""Construit les images Docker en local et les envoie sur un hôte par SSH (docker save | ssh docker load).

Pas de registre : l'hôte n'a besoin d'aucun accès sortant pour les images. Une image n'est transférée que si l'hôte
n'a pas déjà le même identifiant (docker image inspect), sinon elle est seulement étiquetée.

Images :
  - plateforme : atelier/web et atelier/agent, étiquetées par leur identifiant (tag immuable, jamais « latest ») ;
  - terminal web : ctf-debian-xterm (tools/ctf-debian-xterm) ;
  - challenges : les « image: » des boxes de challs/*/set.yml (et challenge.yml), construites avec le docker-compose.yml
    du dossier qui déclare cette image. Ces noms n'ont pas encore de tag (latest implicite) : ne pas les renommer sans
    mettre à jour les set.yml.

Utilisé par deploy/deploy.py (commande « images »). Seul, il construit et liste :
    python tools/push_images/push_images.py [--only nom ...]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


@dataclass
class Image:
    name: str              # nom local (sans tag pour la plateforme : le tag est calculé après construction)
    context: Path
    dockerfile: str | None = None
    platform: bool = False  # atelier/web, atelier/agent : tag = identifiant de l'image


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kw)


def _compose_builds(compose: Path) -> dict[str, tuple[Path, str | None]]:
    """image -> (contexte, dockerfile) pour les services d'un docker-compose.yml qui ont build + image."""
    data = yaml.safe_load(compose.read_text(encoding="utf-8")) or {}
    out = {}
    for svc in (data.get("services") or {}).values():
        if not isinstance(svc, dict) or "image" not in svc or "build" not in svc:
            continue
        b = svc["build"]
        ctx, df = (b, None) if isinstance(b, str) else (b.get("context", "."), b.get("dockerfile"))
        out[str(svc["image"])] = ((compose.parent / str(ctx).strip()).resolve(), df)
    return out


def _box_images(doc) -> set[str]:
    found = set()
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k == "image" and isinstance(v, str):
                found.add(v)
            else:
                found |= _box_images(v)
    elif isinstance(doc, list):
        for v in doc:
            found |= _box_images(v)
    return found


def challenge_images(challs: Path) -> tuple[list[Image], list[str]]:
    """Images des challenges et noms introuvables (aucun docker-compose.yml ne sait les construire)."""
    wanted: dict[str, Path] = {}
    for f in sorted([*challs.rglob("set.yml"), *challs.rglob("challenge.yml")]):
        for name in _box_images(yaml.safe_load(f.read_text(encoding="utf-8"))):
            wanted.setdefault(name, f.parent)
    builds: dict[str, tuple[Path, str | None]] = {}
    for compose in sorted(challs.rglob("docker-compose.yml")):
        for name, spec in _compose_builds(compose).items():
            builds.setdefault(name, spec)
    images, missing = [], []
    for name in sorted(wanted):
        if name in builds:
            images.append(Image(name, *builds[name]))
        else:
            missing.append(name)
    return images, missing


def all_images(only: list[str] | None = None) -> tuple[list[Image], list[str]]:
    images = [
        Image("atelier/web", REPO / "platform/web", platform=True),
        Image("atelier/agent", REPO / "platform/agent", platform=True),
        Image("ctf-debian-xterm", REPO / "tools/ctf-debian-xterm"),
    ]
    chall, missing = challenge_images(REPO / "challs")
    images += chall
    if only:
        images = [i for i in images if i.name in only]
    return images, missing


def build(img: Image) -> str:
    """Construit l'image ; renvoie la référence à envoyer (nom:tag)."""
    cmd = ["docker", "build", "-q", "-t", img.name + (":build" if img.platform else ""), str(img.context)]
    if img.dockerfile:
        cmd[2:2] = ["-f", str(img.context / img.dockerfile)]
    print(f"  construction {img.name} ({img.context.relative_to(REPO)})", flush=True)
    run(cmd, stdout=subprocess.DEVNULL)
    if not img.platform:
        return img.name if ":" in img.name else img.name + ":latest"
    iid = local_id(img.name + ":build")
    ref = f"{img.name}:{iid.split(':', 1)[1][:12]}"
    run(["docker", "tag", img.name + ":build", ref])
    return ref


def local_id(ref: str) -> str:
    return run(["docker", "image", "inspect", "-f", "{{.Id}}", ref], capture_output=True, text=True).stdout.strip()


def remote_id(ssh: list[str], ref: str) -> str | None:
    r = subprocess.run([*ssh, f"sudo docker image inspect -f '{{{{.Id}}}}' {ref} 2>/dev/null || true"],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip() or None


def push(ssh: list[str], ref: str) -> str:
    """Envoie ref sur l'hôte si besoin. Renvoie 'à jour', 'étiquetée' ou 'envoyée'."""
    lid = local_id(ref)
    if remote_id(ssh, ref) == lid:
        return "à jour"
    # Même contenu déjà présent sous un autre tag : un simple docker tag suffit.
    r = subprocess.run([*ssh, f"sudo docker image inspect {lid} >/dev/null 2>&1 && sudo docker tag {lid} {ref} && echo ok"],
                       capture_output=True, text=True)
    if r.stdout.strip() == "ok":
        return "étiquetée"
    save = subprocess.Popen(["docker", "save", ref], stdout=subprocess.PIPE)
    gz = subprocess.Popen([sys.executable, "-c", _GZIP], stdin=save.stdout, stdout=subprocess.PIPE)
    save.stdout.close()
    ld = subprocess.run([*ssh, "gzip -dc | sudo docker load -q"], stdin=gz.stdout, capture_output=True, text=True)
    gz.stdout.close()
    if save.wait() or gz.wait() or ld.returncode:
        raise RuntimeError(f"échec de l'envoi de {ref} : {ld.stderr.strip()}")
    if remote_id(ssh, ref) != lid:
        raise RuntimeError(f"{ref} : identifiant différent sur l'hôte après chargement")
    return "envoyée"


# Compression en flux (le PC Windows n'a pas forcément gzip) ; niveau 3 : le lien réseau reste le goulot.
_GZIP = ("import gzip,shutil,sys;"
         "g=gzip.GzipFile(fileobj=sys.stdout.buffer,mode='wb',compresslevel=3);"
         "shutil.copyfileobj(sys.stdin.buffer,g,1<<20);g.close()")


def build_and_push(ssh: list[str] | None, only: list[str] | None = None) -> dict[str, str]:
    """Construit (et envoie si ssh) ; renvoie {nom: référence} pour les images construites."""
    images, missing = all_images(only)
    for name in missing:
        print(f"  ⚠ {name} : référencée par un challenge mais aucun docker-compose.yml ne la construit", file=sys.stderr)
    refs, failed = {}, []
    for img in images:
        try:
            ref = build(img)
        except subprocess.CalledProcessError:
            print(f"  ✗ {img.name} : échec de la construction", file=sys.stderr)
            failed.append(img.name)
            continue
        refs[img.name] = ref
        if ssh:
            print(f"  {ref} : {push(ssh, ref)}", flush=True)
    if failed:
        print(f"  ⚠ non construites : {', '.join(failed)}", file=sys.stderr)
    return refs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", help="noms d'images à traiter")
    ap.add_argument("--list", action="store_true", help="liste sans construire")
    args = ap.parse_args()
    images, missing = all_images(args.only)
    if args.list:
        for i in images:
            print(f"{i.name:32} {i.context.relative_to(REPO)}")
        for m in missing:
            print(f"{m:32} (introuvable)")
        return 0
    for name, ref in build_and_push(None, args.only).items():
        print(f"{name:32} {ref}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
