# platform/web

Serveur web de la plateforme (FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL). Spécification : [docs/specs.md](../../docs/specs.md).

**Ne pas ajouter de `__init__.py` dans `platform/`** : ce dossier porte le nom d'un module de la bibliothèque standard.

## État

Modèle de données, indexation des challenges depuis `challs/`, **authentification** (connexion, inscription avec code de
classe, liens d'activation / réinitialisation, import CSV, API enseignant). Choix de sécurité : [docs/specs.md §3.1](../../docs/specs.md).
**Pages étudiant** (hors event) : catalogue, énoncé Markdown, fichiers joints, indices, soumission de flags et de QCM,
points, classement filtrable (classe, période), langue FR/EN.
**Instances** via l'agent (`ATELIER_AGENT_URL`) : lancer, prolonger, arrêter, terminal (xterm), quota de 3 boxes,
variables `{{ box.* }}` des sujets, accès web par ticket + cookie d'instance + ForwardAuth, flags dynamiques et détection
du partage, balayage et réconciliation toutes les 60 s.
**Pas encore** : instances partagées, édition des challenges depuis l'interface, archivage annuel, gestion fine des
comptes (promotion, désactivation).

| Fichier | Rôle |
|---|---|
| `app/config.py` | Réglages (`ATELIER_*`). `ATELIER_SECRET_KEY` est obligatoire, 32 caractères minimum en `prod`. |
| `app/security.py` | argon2id, jetons aléatoires et leur hachage, codes de classe. |
| `app/auth.py` | Sessions, cookies, CSRF (dépendance globale), limitation de débit, `require_user` / `require_teacher`. |
| `app/accounts.py` | Inscription, liens d'activation / réinitialisation, import et export CSV. |
| `app/routes_auth.py` | Pages `/login`, `/register`, `/activate/{jeton}`, `/account`. |
| `app/play.py` | Challenges visibles, rendu des énoncés (Jinja sandbox + Markdown sans HTML), validation, points, classement. |
| `app/routes_student.py` | Pages `/`, `/sets/{id}`, `/c/{id}`, réponses, fichiers joints, `/scoreboard`. |
| `app/events.py` | Events : inscription (classes ou comptes), event actif, périmètre des challenges, résultats et export CSV, classement. API : `/api/teacher/events*`. |
| `app/realtime.py` · `app/routes_live.py` · `app/dashboard.py` · `static/live.js` | Temps réel : signaux `pg_notify`/`LISTEN`, flux SSE, tableau de bord enseignant (`/teacher/dashboard`), classement en direct. |
| `app/notify.py` · `templates/base.html` · `templates/_notify.html` · `static/ui.js` | Cadre des pages : index repliable (thèmes → sujets), panneau de notifications (fin de vie des instances, messages des enseignants `broadcasts`, `/notify/fragment` et `/notify/stream`). |
| `app/quiz.py` · `app/routes_quiz.py` · `static/quiz.js` | Questionnaires chronométrés : chrono côté serveur, sauvegarde automatique, validation verrouillée, balayage, réinitialisation. |
| `app/routes_teacher_ui.py` · `templates/teacher_*.html` · `static/teacher.js` | Interface enseignant (`/teacher`) : réglages, classes, import CSV, liens, events, réinitialisation des questionnaires. |
| `app/instances.py` | Cycle de vie des instances (quota, verrou par étudiant, appel à l'agent, balayage, réconciliation). |
| `app/instance_access.py` · `app/routes_instances.py` | Ticket, cookie d'instance, ForwardAuth ; pages et actions des instances. |
| `app/agent_client.py` | Client HTTP de l'agent. |
| `app/editor.py` · `app/routes_editor.py` · `templates/teacher_challs.html` `teacher_edit.html` `teacher_diff.html` | Éditeur web des challenges (`/teacher/challs`) : liste blanche de fichiers, validation, copie des originaux (`ATELIER_EDITS_DIR`), diff, patch `git apply`, annulation. |
| `app/routes_teacher.py` | API `/api/teacher/…` : classes et codes, import CSV, lien de réinitialisation, ouverture de la plateforme. |
| `app/mailer.py` | Envoi SMTP facultatif (`ATELIER_SMTP_*`), en tâche de fond. |
| `app/models.py` | Les 17 tables (comptes, classes, events, challenges, soumissions, scores, questionnaires, instances, hôtes). |
| `app/challenges.py` | `sync_challenges` : lit `set.yml` / `challenge.yml` (fichiers = référence), met la base à jour, désactive sans supprimer. |
| `app/main.py` | Application FastAPI. |
| `app/cli.py` | `sync-challenges`, `create-teacher --email --name` (affiche un lien d'activation), `purge-sessions`. |
| `migrations/` | Alembic. La base est créée par `alembic upgrade head`, jamais par `create_all`. |

## Développement local (SQLite, sans Docker)

```bash
cd platform/web
python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"     # Linux : .venv/bin/python
export ATELIER_SECRET_KEY=dev-uniquement          # PowerShell : $env:ATELIER_SECRET_KEY = "dev-uniquement"
.venv/Scripts/alembic upgrade head                # crée ./atelier.db
.venv/Scripts/python -m app.cli sync-challenges
.venv/Scripts/python -m app.cli create-teacher --email moi@exemple.org --name "Moi"   # ouvrir le lien affiché
.venv/Scripts/python -m uvicorn app.main:app_factory --factory --reload
python -m pytest
```

## Avec Docker (PostgreSQL)

```bash
cd platform/compose
cp env.default .env        # renseigner POSTGRES_PASSWORD et ATELIER_SECRET_KEY (openssl rand -hex 32)
docker compose -f docker-compose.web.yml up -d --build
curl http://127.0.0.1:8000/healthz
docker compose -f docker-compose.web.yml exec web python -m app.cli create-teacher --email moi@exemple.org --name "Moi"
```

Appels à l'API enseignant (htmx ou script) : lire le cookie `atelier_csrf` (`__Host-atelier_csrf` en HTTPS) ou la balise
`<meta name="csrf-token">`, et l'envoyer dans l'en-tête `X-CSRF-Token`.

Au démarrage le conteneur applique les migrations puis indexe `challs/` (monté en lecture seule). Ne lancer qu'**une**
instance du service `web`.

## Modifier le schéma

1. Modifier `app/models.py`.
2. `ATELIER_DATABASE_URL=sqlite:///tmp.db alembic revision --autogenerate -m "description" --rev-id 0002`
3. Relire la migration. Le test `test_migrations_match_models` échoue si un modèle et les migrations divergent.

## Vérifications

Tests sur SQLite (`pytest`). Sur PostgreSQL (compose ci-dessus) : migrations 0001 et 0002, indexation des challenges et
parcours complet d'authentification vérifiés à la main (création d'enseignant, import CSV, activation, inscription).
