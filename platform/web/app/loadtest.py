"""Test de charge : des étudiants virtuels parcourent les ateliers par de vraies requêtes HTTP.

Les comptes sont créés directement en base (comme les tests), mais toute la navigation simulée — connexion,
pages d'atelier, lancement/arrêt d'instance, soumission de flags — passe par le vrai serveur web, avec le
jeton CSRF lu dans le cookie posé par la réponse, exactement comme un navigateur le ferait.

Nécessite un accès à PostgreSQL (comptes, liste des challenges, nettoyage) : à lancer depuis le conteneur web,
par exemple ::

    docker compose exec web python -m app.loadtest --students 50

Par défaut, cible http://127.0.0.1:8000 (le conteneur s'interroge lui-même) ; ``--base-url`` pour viser un
autre serveur joignable depuis là où tourne le script. Supprime à la fin les comptes et la classe créés pour
le test (``--keep`` pour les garder, par exemple pour inspecter les soumissions après coup).
"""
from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time
import uuid
from dataclasses import dataclass, field

import httpx

from .accounts import create_class, register_student
from .agent_client import HttpAgent
from .auth import csrf_cookie_name, platform_open, session_cookie_name
from .challenges import sync_challenges
from .config import Settings, get_settings
from .db import make_engine, make_sessionmaker
from .instances import active_instances, box_plan, stop as stop_instance
from .models import InstanceKind, SchoolClass, User, ValidationType
from .play import _accepted_flags, visible_challenges
from .security import dynamic_flag

PASSWORD = "ChargeAtelier-2026!"
EMAIL_DOMAIN = "loadtest.atelierctf.invalid"


@dataclass
class ChallengeInfo:
    id: str
    box: str | None       # nom de la box non partagée à lancer avant ce challenge (déjà lancée : None à ignorer)
    dynamic: bool
    prefix: str
    static_flag: str

    def flag_for(self, user_id: int, secret: str) -> str:
        if self.dynamic:
            return dynamic_flag(secret, user_id, self.id, self.prefix)
        return self.static_flag


@dataclass
class Atelier:
    set_id: str
    challenges: list[ChallengeInfo]


@dataclass
class Student:
    index: int
    user_id: int
    email: str
    success_prob: float  # probabilité de répondre juste à chaque challenge, tirée une fois par étudiant


@dataclass
class Counters:
    logged_in: int = 0
    login_failed: int = 0
    instances_started: int = 0
    instances_stopped: int = 0
    flags_submitted: int = 0
    flags_correct: int = 0
    flags_wrong: int = 0
    students_done: int = 0
    students_failed: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# --------------------------------------------------------------------------- préparation (base de données)

def build_plan(db, settings: Settings) -> list[Atelier]:
    """Ateliers et challenges à flag, publics et hors questionnaire chronométré, dans l'ordre d'affichage."""
    ateliers: dict[str, Atelier] = {}
    order: list[str] = []
    for ch in visible_challenges(db, event=None):
        if ch.set.quiz_duration or ch.validation_type != ValidationType.flag:
            continue
        if ch.set_id not in ateliers:
            ateliers[ch.set_id] = Atelier(ch.set_id, [])
            order.append(ch.set_id)
        plan = box_plan(ch, settings)
        v = ch.spec.get("validation") or {}
        ateliers[ch.set_id].challenges.append(ChallengeInfo(
            id=ch.id, box=plan.box if (plan is not None and not plan.shared) else None,
            dynamic=bool(v.get("dynamic")), prefix=str(v.get("prefix", "")),
            static_flag=next(iter(_accepted_flags(v)), ""),
        ))
    return [ateliers[k] for k in order if ateliers[k].challenges]


def setup(db, settings: Settings, n: int, min_prob: float, max_prob: float, rng: random.Random,
         run_id: str) -> tuple[SchoolClass, list[Student], list[Atelier]]:
    result = sync_challenges(db, settings.challs_dir)
    db.commit()
    if result.errors:
        print(f"Avertissement : {len(result.errors)} erreur(s) de synchronisation des challenges (ignorées).",
              file=sys.stderr)
    ateliers = build_plan(db, settings)
    cls = create_class(db, f"Test de charge {run_id}")
    students = []
    for i in range(1, n + 1):
        email = f"loadtest-{run_id}-{i:03d}@{EMAIL_DOMAIN}"
        user = register_student(db, name=f"Étudiant charge {i:03d}", email=email, password=PASSWORD,
                                join_code=cls.join_code)
        students.append(Student(index=i, user_id=user.id, email=email,
                                success_prob=rng.uniform(min_prob, max_prob)))
    db.commit()
    return cls, students, ateliers


def cleanup(db, settings: Settings, cls: SchoolClass, students: list[Student]) -> None:
    agent = (HttpAgent(settings.agent_url, settings.agent_token.get_secret_value())
             if settings.agent_url and settings.agent_token else None)
    try:
        if agent is not None:
            for student in students:
                for inst in active_instances(db, student.user_id):
                    try:
                        stop_instance(db, agent, inst)
                    except Exception as exc:  # noqa: BLE001 - nettoyage au mieux, un échec ne doit pas en bloquer d'autres
                        print(f"  arrêt instance {inst.id} : {exc}", file=sys.stderr)
    finally:
        if agent is not None:
            agent.close()
    for student in students:
        user = db.get(User, student.user_id)
        if user is not None:
            db.delete(user)
    row = db.get(SchoolClass, cls.id)
    if row is not None:
        db.delete(row)
    db.commit()


# --------------------------------------------------------------------------- un étudiant virtuel (HTTP)

def _csrf(client: httpx.AsyncClient, cookie_name: str) -> str:
    tok = client.cookies.get(cookie_name)
    if not tok:
        raise RuntimeError("cookie CSRF absent (session non établie)")
    return tok


async def _stop_boxes(client: httpx.AsyncClient, sm, user_id: int, cookie_name: str, counters: Counters) -> None:
    def _ids() -> list[str]:
        with sm() as db:
            return [i.id for i in active_instances(db, user_id, InstanceKind.box)]
    for iid in await asyncio.to_thread(_ids):
        resp = await client.post(f"/instances/{iid}/stop", data={},
                                 headers={"X-CSRF-Token": _csrf(client, cookie_name)})
        if resp.status_code < 400:
            async with counters.lock:
                counters.instances_stopped += 1


async def run_student(student: Student, ateliers: list[Atelier], sm, base_url: str, cookie_name: str,
                      session_cookie: str, start_delay: float, flag_delay: float, secret: str,
                      counters: Counters, rng: random.Random) -> None:
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=30.0, follow_redirects=True) as client:
            await client.get("/login")
            await client.post("/login", data={"email": student.email, "password": PASSWORD, "next": "/"},
                              headers={"X-CSRF-Token": _csrf(client, cookie_name)})
            if session_cookie not in client.cookies:
                async with counters.lock:
                    counters.login_failed += 1
                return
            async with counters.lock:
                counters.logged_in += 1

            for atelier in ateliers:
                await client.get(f"/sets/{atelier.set_id}")
                started_boxes: set[str] = set()
                for ci in atelier.challenges:
                    if ci.box is None or ci.box in started_boxes:
                        continue
                    await client.get(f"/c/{ci.id}")
                    resp = await client.post(f"/c/{ci.id}/instance", data={"next": f"/c/{ci.id}"},
                                             headers={"X-CSRF-Token": _csrf(client, cookie_name)})
                    if resp.status_code < 400:
                        started_boxes.add(ci.box)
                        async with counters.lock:
                            counters.instances_started += 1
                        await asyncio.sleep(start_delay)

                for ci in atelier.challenges:
                    await client.get(f"/c/{ci.id}")
                    correct = rng.random() < student.success_prob
                    flag = ci.flag_for(student.user_id, secret) if correct else f"faux-{uuid.uuid4().hex[:12]}"
                    await client.post(f"/c/{ci.id}/answer", data={"flag": flag, "back": ""},
                                      headers={"X-CSRF-Token": _csrf(client, cookie_name)})
                    async with counters.lock:
                        counters.flags_submitted += 1
                        counters.flags_correct += int(correct)
                        counters.flags_wrong += int(not correct)
                    await asyncio.sleep(flag_delay)

                if started_boxes:
                    await _stop_boxes(client, sm, student.user_id, cookie_name, counters)

            async with counters.lock:
                counters.students_done += 1
    except Exception as exc:  # noqa: BLE001 - un étudiant en échec ne doit pas arrêter les autres
        async with counters.lock:
            counters.students_failed += 1
        print(f"\nÉtudiant {student.index} ({student.email}) : échec — {exc}", file=sys.stderr)


# --------------------------------------------------------------------------- affichage de la progression

async def progress_task(counters: Counters, total_students: int, total_flags: int, stop_event: asyncio.Event) -> None:
    start = time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        line = (f"\r[{elapsed:6.1f}s] connectés {counters.logged_in}/{total_students} (échecs "
                f"{counters.login_failed}) · terminés {counters.students_done} · en échec "
                f"{counters.students_failed} · instances {counters.instances_started} démarrées / "
                f"{counters.instances_stopped} arrêtées · flags {counters.flags_submitted}/{total_flags} "
                f"(✓ {counters.flags_correct} / ✗ {counters.flags_wrong})")
        sys.stdout.write(line.ljust(150))
        sys.stdout.flush()
        if stop_event.is_set():
            break
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            pass
    sys.stdout.write("\n")
    sys.stdout.flush()


# --------------------------------------------------------------------------- orchestration

async def main_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    secret = settings.secret_key.get_secret_value()
    rng = random.Random(args.seed)
    run_id = uuid.uuid4().hex[:8]

    with sm() as db:
        if not platform_open(db):
            print("La plateforme est fermée aux étudiants (réglage enseignant) : ouvrez-la avant de lancer le "
                 "test de charge.", file=sys.stderr)
            return 1
        cls, students, ateliers = setup(db, settings, args.students, args.min_prob, args.max_prob, rng, run_id)

    n_challenges = sum(len(a.challenges) for a in ateliers)
    if not ateliers:
        print("Aucun challenge à flag visible (hors questionnaires chronométrés) : rien à tester.", file=sys.stderr)
        with sm() as db:
            cleanup(db, settings, cls, students)
        return 1

    print(f"{len(students)} étudiant(s) virtuel(s), {len(ateliers)} atelier(s), {n_challenges} challenge(s) à "
         f"flag chacun (run {run_id}).")

    counters = Counters()
    stop_event = asyncio.Event()
    progress = asyncio.create_task(progress_task(counters, len(students), len(students) * n_challenges, stop_event))

    cookie_name = csrf_cookie_name(settings)
    session_cookie = session_cookie_name(settings)
    sem = asyncio.Semaphore(args.concurrency) if args.concurrency > 0 else None

    async def bounded(student: Student) -> None:
        if sem is None:
            await run_student(student, ateliers, sm, args.base_url, cookie_name, session_cookie,
                              args.start_delay, args.flag_delay, secret, counters, rng)
        else:
            async with sem:
                await run_student(student, ateliers, sm, args.base_url, cookie_name, session_cookie,
                                  args.start_delay, args.flag_delay, secret, counters, rng)

    await asyncio.gather(*(bounded(s) for s in students))
    stop_event.set()
    await progress

    print(f"Terminé : {counters.students_done} ok, {counters.students_failed} en échec, "
         f"{counters.login_failed} connexion(s) refusée(s), {counters.flags_correct} flag(s) correct(s) sur "
         f"{counters.flags_submitted} soumis, {counters.instances_started} instance(s) démarrée(s) / "
         f"{counters.instances_stopped} arrêtée(s).")

    if args.keep:
        print(f"--keep : comptes et classe conservés (classe « {cls.name} », id {cls.id}).")
        return 0

    with sm() as db:
        cleanup(db, settings, cls, students)
    print("Nettoyage terminé : comptes de test et classe supprimés.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.loadtest")
    ap.add_argument("--students", type=int, default=50)
    ap.add_argument("--min-prob", type=float, default=0.40, help="probabilité basse de bonne réponse (0-1)")
    ap.add_argument("--max-prob", type=float, default=1.0, help="probabilité haute de bonne réponse (0-1)")
    ap.add_argument("--start-delay", type=float, default=10.0, help="pause après le lancement d'une instance (s)")
    ap.add_argument("--flag-delay", type=float, default=1.0, help="pause entre deux soumissions de flag (s)")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--concurrency", type=int, default=0, help="étudiants simultanés (0 = tous en même temps)")
    ap.add_argument("--seed", type=int, default=None, help="graine aléatoire (reproductibilité)")
    ap.add_argument("--keep", action="store_true", help="ne pas supprimer les comptes de test à la fin")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
