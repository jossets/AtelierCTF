# CLAUDE.md — AtelierCTF

## Contexte du projet

AtelierCTF est une **plateforme pédagogique de CTF** (Capture The Flag), suite de l'atelier
[mon_premier_ctf](https://github.com/monpremierctf/mon_premier_ctf), conçu pour faire découvrir
les CTF à des grands débutants.

- Public : essentiellement des **étudiants** (cours universitaires, ateliers en **IUT Réseaux & Télécoms**).
- Usage :
  - ateliers encadrés (30 étudiants, 4 h) ;
  - CTF de fin d'année (800 étudiants, 1 semaine).
- Les challenges sont **volontairement vulnérables** (SQLi, LFI, upload, buffer overflow, élévation de
  privilèges, vieux services comme vsftpd 2.3.4, heartbleed, shellshock…). C'est le but pédagogique :
  ces vulnérabilités ne doivent **pas** être « corrigées » sauf demande explicite.
- Chaque challenge s'exécute dans un conteneur Docker isolé, démarré à la demande pour un étudiant.

Langues : **français** en principal, **anglais** en second (interface et sujets traduits). Code, commentaires et docs en
français ou en anglais.

## Chantier en cours : réécriture de la plateforme

**La spécification de référence est [docs/specs.md](docs/specs.md).** La lire avant toute tâche sur la plateforme et
la mettre à jour quand une décision change.

Résumé des choix :

- **Web** : FastAPI + PostgreSQL + Jinja2/htmx, temps réel en SSE, aucun CDN (fonctionnement hors Internet).
- **Agent** : un agent Python par hôte de challenges, seul composant ayant accès au socket Docker. Il remplace
  `tools/challenge-box-provider`.
- **Routage** : Traefik v3.
- **Challenges** : format `challenge.yml` + `README.fr.md`/`README.en.md`. Les `challenges.cfg` sont convertis une fois
  par `tools/cfg2yml`.

## Organisation du dépôt

| Chemin | Rôle |
|---|---|
| `docs/specs.md` | Spécification de la nouvelle plateforme (référence). |
| `challs/` | Contenus des challenges : `ctf-demo/` (exemples de tous les types), `ctf-logs/`, `ctf-elk/`, `ctf-supervision/`, `ctf-caldera/`, `ctf-metasploit/`, `ctf-mitre/`, `ctf-but3-R501/`. **Source de vérité** des challenges. |
| `challenges_list.cfg(.default)` | Liste des jeux actifs (ancien format). Le `.default` référence des dossiers absents (`ctf-intro/`, `ctf-training/`). |
| `tools/challenge-box-provider/` | Ancien orchestrateur Go (Traefik 1.7). **Référence seulement**, remplacé par l'agent. |
| `tools/ctf-debian-xterm/` | Image du terminal web étudiant (Ubuntu 22.04 + ttyd + outils, dont Metasploit Framework pour `ctf-metasploit`). À reconstruire après modification du Dockerfile (nécessite un accès réseau en sortie à la construction, pour l'installateur officiel de Metasploit). |
| `web_server/traefik_acme/` | Ancienne configuration Traefik 1.7 de prod (domaines yoloctf.org). Référence seulement. |
| `deploy/` | Production : `deploy.py` (setup, env, images, up, sync, status, logs, create-teacher), `sites/*.yml`, `host/setup-host.sh`, `prod/` (compose + Traefik). Voir `deploy/README.md`. `servers.yml` et `creds/` ne doivent jamais être commités. |
| `platform/web/` | Serveur web (FastAPI, SQLAlchemy, Alembic) : squelette en place, voir son `README.md`. Pas de `__init__.py` dans `platform/` (nom d'un module standard). |
| `platform/compose/` | `docker-compose.web.yml` (web + PostgreSQL) et `env.default`. |
| `platform/agent/` | Agent Docker par hôte (FastAPI + SDK docker) : API, réseaux par étudiant, relais TCP, nettoyage. Voir son `README.md`. |
| `platform/traefik/` | Configuration dynamique fixe de Traefik v3 (ForwardAuth, route du ticket). Les routes des instances viennent de l'agent (provider HTTP). |
| `tools/cfg2yml/` | Migration `challenges.cfg` → YAML (faite : `challs/*/set.yml`, `challenge.yml`). Les `challenges.cfg` restent jusqu'à validation. |
| `tools/push_images/` | Construction locale et transfert des images vers un hôte (`docker save \| ssh docker load`), utilisé par `deploy.py images`. |

### Ancien format `challenges.cfg` (à migrer)

Fichier INI :

- `[Intro]` : `theme`, `category`, `label`, `docker`, `timer`, `description`.
- Une section par challenge : `name`, `value`, `category`, `flag`, `type` (`QCM`/`Text`), un bloc `QCM:` avec des
  lignes `+`/`-`, `maxtry`, `hint*`, `file`, `docker`, `flag_type: dynamic` + `flag_location`.
- Les lignes de `description` commencent par un espace ou une tabulation. Une ligne `.` = saut de ligne.
- Balisage maison : `__gras__`, listes `~`, LaTeX `\( \)`.
- Variables non homogènes : `IPSERVER`, `WEBSERVER_URL`, `CHALL_DOCKERNAME`, `{IP_SERVER}`.

Le nouveau format est décrit dans `docs/specs.md` §5.

## Environnement

- **Dev** : Windows 11, Docker Desktop + WSL. Tests locaux avec un firewall en sortie.
- **Prod** : 1 ou 2 serveurs Ubuntu OVH, Traefik v3 sur 80/443. Certificats wildcard par DNS-01 via l'API OVH.

## Répartition du travail entre modèles

Deux modèles sont utilisés. Le modèle recommandé dépend de la tâche, pas de l'étape :

| Tâche | Modèle | Effort |
|---|---|---|
| Code applicatif courant : `cfg2yml`, modèles SQLAlchemy, migrations, routes CRUD, templates Jinja/htmx, i18n, import/export CSV, éditeur et export de patch, tests unitaires, docs | **Sonnet 5.5** | medium |
| Conception et implémentation de l'**agent Docker** (réseaux par étudiant, mode isolé ou avec Internet, quotas, nettoyage, réconciliation) | **Opus 5.5** | high |
| **Sécurité** : authentification, liens d'activation, ForwardAuth Traefik, cookies des instances, flags dynamiques (HMAC), relecture `/security-review` en fin d'étape | **Opus 5.5** | high |
| **Concurrence et temps** : questionnaire chronométré (validation automatique côté serveur), SSE + `LISTEN/NOTIFY` | **Opus 5.5** | medium |
| Traefik v3 en multi-hôtes, ACME OVH, déploiement prod | **Opus 5.5** | medium |
| Bug non résolu après 2 tentatives, ou changement de la spec / de l'architecture | **Opus 5.5** | high |

**Règle pour Claude** :

- Au début de chaque tâche, et avant de passer à une tâche d'une autre ligne du tableau, comparer le modèle actif à
  celui recommandé.
- S'ils diffèrent, le signaler à l'utilisateur en une ligne, au moment où le changement est le plus utile (avant de
  commencer la tâche, pas au milieu), par exemple : « 🔁 Tâche suivante : agent Docker → passer sur Opus 5.5 (`/model`) ».
- Ne pas bloquer : continuer si l'utilisateur ne change pas de modèle.

## Conventions

- Ne pas toucher aux flags existants ni aux identifiants de challenge : ils deviennent les `id` du nouveau format et sont
  référencés par les soumissions.
- Ne pas committer de secrets : `.env`, `acme.json`, `deploy/creds/`, clés, mots de passe réels.
- Images Docker : tags figés, pas de `latest`. Pour un **challenge**, la version vulnérable fait souvent partie de
  l'exercice : ne pas la mettre à jour sans vérifier que le challenge reste résolvable.
- Scripts bash : fins de ligne LF (le dépôt est édité sous Windows, attention aux CRLF qui cassent les scripts dans les
  conteneurs).
- Commits et PR seulement sur demande, sur une branche dédiée plutôt que `main`. Le commit des challenges modifiés via
  l'interface est fait à la main par un développeur.
