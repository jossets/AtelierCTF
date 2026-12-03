# AtelierCTF — Spécifications de la nouvelle plateforme

Statut : **v0.3** (2026-12-02). Plus de question ouverte (§12).

## 1. Objectif

Plateforme de formation au fonctionnement de type CTF :

- affiche des **instructions** (cours, sujets) en Markdown + LaTeX, en français et en anglais ;
- **instancie des conteneurs Docker** par étudiant (un ou plusieurs services par challenge) ;
- **valide** des flags (statiques ou dynamiques) et des QCM ;
- gère des **classes** et des **events**, et affiche les **résultats en temps réel**.

Remplace la plateforme PHP historique et `tools/challenge-box-provider`.

## 2. Contextes d'usage et dimensionnement

| Contexte | Étudiants | Durée | Simultanés (hypothèse) | Instances simultanées (hypothèse) |
|---|---|---|---|---|
| Atelier en salle | 30 | 4 h | 30 | ~30 xterm + ~90 instances |
| CTF de fin d'année | 800 | 1 semaine | pic ~150 | ~150 xterm + ~450 instances |

Règles d'instances : **3 instances actives au maximum par étudiant** (le xterm ne compte pas). À la 4ᵉ, la plus ancienne est
arrêtée. Durée de vie de **1 h**, que l'étudiant peut **prolonger** ou **arrêter plus tôt**.

Hébergement :

- **Dev / test** : poste local (Docker Desktop + WSL) ou VM, avec un firewall en sortie.
- **Prod** : 1 ou 2 serveurs OVH avec accès Internet.
  - Serveur A : Traefik + web + PostgreSQL + agent de challenges.
  - Serveur B (optionnel) : Traefik + agent de challenges.
  - Chaque étudiant est rattaché à un hôte de challenges, choisi à la première instance selon la charge.

Points d'attention Docker pour ce volume :

- **`default-address-pools`** dans `daemon.json` : par défaut Docker ne sait créer que quelques centaines de réseaux bridge.
  Prévoir par exemple `10.128.0.0/9` découpé en `/24` (32 768 réseaux).
- Un réseau par étudiant est créé **uniquement s'il a une instance active**, et supprimé quand il n'en a plus.
- Limites systématiques par conteneur : `mem_limit`, `cpus`, `pids_limit`.
- Les challenges gourmands (Splunk, Caldera, ELK…) ne sont pas instanciés par étudiant mais en **instance partagée** (§6.5).

## 3. Rôles et comptes

| Rôle | Droits |
|---|---|
| `teacher` | Contrôle total (équivalent admin) : comptes, rôles, classes, events, challenges, édition, résultats, ouverture et fermeture de la plateforme. |
| `student` | Lit les challenges, lance, prolonge et arrête ses instances, y accède, soumet flags et QCM, voit son score (selon le mode). |

Création des comptes :

- **Atelier** : l'étudiant crée son compte lui-même depuis l'interface web, avec un **code de classe** affiché par l'enseignant.
- **CTF de fin d'année** : import **CSV `nom,email`** → comptes créés **sans mot de passe** et ajoutés à une classe. Chaque
  compte reçoit un **lien d'activation** à usage unique et à durée limitée, qui permet de choisir son mot de passe. Ce lien peut
  être :
  - envoyé **par email** (SMTP configurable, envoi groupé depuis l'interface) ;
  - et/ou **copié par un enseignant** pour être transmis en message privé, par exemple sur le Discord de l'event.
    L'interface propose un export CSV `nom,email,lien`.
- Le même mécanisme sert à la **réinitialisation** d'un mot de passe.
- Le premier enseignant est créé à l'installation (commande CLI).

### 3.1 Sécurité de l'authentification (implémentée)

Menace propre à la plateforme : les challenges sont vulnérables (XSS…) et peuvent tourner sur des sous-domaines du même site.

| Point | Choix |
|---|---|
| Mots de passe | argon2id (m = 19 Mio, t = 2, p = 1), 8 à 128 caractères, rehachage à la connexion si les paramètres changent. Vérification factice pour un e-mail inconnu (pas de découverte des comptes par chronométrage), message d'erreur unique. |
| Sessions | Table `sessions` côté serveur ; le cookie porte un jeton aléatoire de 256 bits, seule son empreinte SHA-256 est stockée. Durée maximale 7 j, expiration après 24 h d'inactivité. Nouvelle session à chaque connexion. Désactivation du compte, réinitialisation ou changement de mot de passe : les autres sessions sont supprimées. |
| Cookies | Sans attribut `Domain` ; `HttpOnly`, `SameSite=Lax` ; en HTTPS, `Secure` et préfixe `__Host-` (un sous-domaine ne peut ni les lire ni les écraser). |
| CSRF | Jeton en double soumission (cookie + champ `csrf_token` ou en-tête `X-CSRF-Token` ; pour un envoi de fichier, paramètre `csrf_token` de l'URL, le corps multipart n'étant pas lu avant le contrôle), exigé sur **toute** méthode non sûre, connexion comprise (dépendance globale de l'application), plus contrôle de l'en-tête `Origin`. Les envois multipart doivent passer le jeton en en-tête. |
| Limitation de débit | En mémoire (une seule instance web) : 10 échecs par (IP, e-mail) et 200 par IP sur 15 min (une salle sort souvent par une seule IP), 100 inscriptions par IP. |
| Liens d'activation et de réinitialisation | Jeton de 256 bits, seul le hachage est stocké, usage unique (même en cas de double envoi simultané), 14 j pour l'activation et 24 h pour la réinitialisation. Émettre un lien invalide les précédents. Construits à partir de `ATELIER_PUBLIC_URL` (obligatoire en prod), jamais de l'en-tête `Host`. Un import CSV ne génère jamais de lien pour un compte enseignant. |
| Export CSV | Cellules commençant par `= + - @` préfixées d'une apostrophe (injection de formules). |
| En-têtes | CSP `default-src 'self'` sans script en ligne, `frame-ancestors 'none'`, `Referrer-Policy: same-origin` (pas `no-referrer` : le navigateur enverrait `Origin: null` sur chaque formulaire), `nosniff`, `Cache-Control: no-store`, corps limité à 2 Mo. |
| Plateforme fermée | Les étudiants ne peuvent plus se connecter ni s'inscrire, et leurs sessions sont refusées ; les enseignants gardent l'accès. |

Derrière Traefik, uvicorn doit recevoir `--forwarded-allow-ips=<IP de Traefik>` : sinon tous les étudiants ont l'IP du
proxy et partagent la même limite de débit.

## 4. Classes, events et modes

- **Classe** : groupe d'étudiants (ex. « BUT2 RT 2026 G1 »).
- **Event** : nom, début et fin, classes et/ou étudiants inscrits, liste de challenges, **mode**, politique réseau.
- **Hors event**, tous les challenges `visibility: public` sont ouverts. Un challenge `visibility: event` n'est visible que dans
  les events qui l'incluent.
- La plateforme peut être **ouverte ou fermée** globalement par un enseignant (les étudiants n'ont alors plus accès).

| | Mode **atelier** | Mode **examen** |
|---|---|---|
| Résultat d'un flag | Validé / non validé | Validé / non validé |
| Résultat d'un QCM | Affiché immédiatement | « Soumis » seulement |
| Score personnel | Visible en direct | Masqué |
| Classement | Visible en direct | Masqué |
| Tableau de bord enseignant | Temps réel | Temps réel |

Règles d'application (implémentées) :

- **Event actif** d'un étudiant : celui dont la fenêtre `[début, fin)` contient l'instant présent et auquel il est inscrit
  (directement ou par une classe). Si plusieurs se chevauchent : l'examen d'abord, puis la fin la plus proche.
- Pendant un event, points et soumissions lui sont rattachés ; ceux acquis hors event restent à part (on repart de zéro).
  À la fin de l'event, ses points sont figés et l'étudiant revient au mode libre.
- **Liste de challenges** : si l'event en a une, l'étudiant ne voit que celle-ci (y compris les `visibility: event`). Sans
  liste, l'event ne change pas ce qui est visible et ne fait que regrouper les points.
- La politique réseau de l'event (si renseignée) remplace le réglage global pour les instances lancées pendant l'event.
- Classement d'un event : accessible aux inscrits en mode atelier, et à tout enseignant. En examen, jamais pour un étudiant,
  et le classement hors event est aussi masqué tant qu'un examen est actif pour lui.
- Un event qui a reçu des réponses ne peut pas être supprimé.
- Limite connue : un étudiant non inscrit à un examen garde l'accès libre à ces challenges et à leurs résultats immédiats.
  Pour un examen strict, fermer la plateforme (réglage global) ou ne l'ouvrir qu'aux inscrits.

Soumission des QCM, en mode examen :

- **QCM sans timer** : il peut être **soumis à nouveau** autant de fois que voulu jusqu'à la fin de l'event. Seule la dernière
  réponse compte, et `max_attempts` ne s'applique pas.
- **QCM dans une catégorie chronométrée** : voir §5.5.
- Le point suit la dernière réponse : ajouté si elle est juste, retiré si elle devient fausse. Chaque envoi est journalisé.
  L'étudiant voit « soumis » (jamais « résolu ») et retrouve ses choix ; les flags, eux, restent validés immédiatement.

Classement **hors event** : un classement global, avec des **filtres par classe, par event et par période**. Par exemple
« BUT2 G1, du 01/10 au 15/10 » ne compte que les points marqués dans cette période.

Notation : **points fixes**, indices **gratuits**. L'objectif est que chacun réussisse, à son rythme. Pas de bonus au premier
qui résout.

## 5. Challenges

### 5.1 Source de vérité : git

- Les fichiers suivis par git dans `challs/` font **référence**. La base de données n'en est qu'un **index** reconstruit au
  chargement (hash de chaque fichier).
- **Édition depuis l'interface web** (`/teacher/challs`, enseignants) : l'enseignant modifie le YAML ou les textes d'un
  challenge ou d'un jeu. Seuls `set.yml`, `challenge.yml` et `README.<langue>.md` sont éditables (jamais Dockerfile,
  script ou fichier joint) ; on peut aussi créer un README manquant.
  - Les changements sont écrits **directement dans les fichiers** de `challs/`, après validation (YAML correct, mêmes
    contrôles que l'indexation, **`id` inchangé**). L'index est mis à jour aussitôt.
  - **Pas de git dans le conteneur** (la production n'a pas de dépôt) : à la **première** modification d'un fichier, son
    original est copié dans `edits/baseline/` (`ATELIER_EDITS_DIR`). Un **indicateur « modifié »** (ou « créé ») compare
    le fichier à cette copie, et le diff est consultable. Deux enseignants qui éditent le même fichier : le second reçoit
    un conflit au lieu d'écraser (empreinte vérifiée à l'enregistrement).
  - La plateforme **ne fait ni commit ni push** : c'est un développeur qui les fait à la main, plus tard.
  - **Export d'un patch** : « Télécharger le patch », pour un challenge, un jeu ou toutes les modifications. C'est un diff
    au format git (`challs/...`) ; le dev l'applique à la racine du dépôt avec `git apply`, puis fait le commit.
  - Après l'export, l'enseignant **annule les modifications locales** (restauration des originaux), pour éviter les
    conflits quand la plateforme sera mise à jour depuis git. `deploy.py up` et `sync` **refusent** d'écraser des
    modifications non récupérées (`--force` pour passer outre).
- **Images Docker** : elles sont construites **à la main**, en local (`docker compose build`), et ne sont pas reconstruites
  depuis l'interface.
  - En mode **multi-hôtes**, on les transfère vers chaque hôte de challenges par **sftp**, puis on les charge.
  - Un script `tools/push_images` automatise l'opération : `docker save | gzip` → sftp → `docker load`.
  - Utiliser `docker save`/`docker load` et **pas** `docker export`/`docker import`, qui perdent `CMD`, `ENTRYPOINT`, `ENV`
    et `EXPOSE`.
  - L'interface indique, pour chaque hôte, **les images manquantes** ou qui ne sont pas à jour (comparaison des digests
    remontés par l'agent).
- L'**identifiant** d'un challenge (`id`) ne change jamais : les soumissions y sont liées.

### 5.2 Arborescence

```
challs/
  ctf-demo/                     # un "jeu" de challenges (ex-dossier avec challenges.cfg)
    set.yml                     # ex-[Intro] : thème, catégorie, label, quiz (timer), boxes du jeu
    README.fr.md / README.en.md # ex-description de [Intro]
    build/ ...                  # Dockerfile(s) et fichiers des images, à leur place actuelle
    capture.pcapng              # fichiers joints, à leur place actuelle (souvent partagés entre challenges)
    nginx/                      # un challenge
      challenge.yml
      README.fr.md / README.en.md
```

Les fichiers joints et les contextes de build **ne bougent pas** : `files:` d'un challenge les désigne par leur chemin
**relatif au dossier du jeu**. Le dossier d'un challenge porte le nom (slugifié) de la section d'origine ; `id` est
`<jeu>-<section>` (ex. `ctf-demo-nginx-challenge-1`) et reste stable.

### 5.3 `challenge.yml` (proposition)

```yaml
id: demo-nginx                  # stable, unique, ne jamais changer
title: { fr: "Web serveur", en: "Web server" }
category: nginx
points: 10
visibility: public              # public | event
order: 10

validation:
  type: flag                    # flag | qcm | none (contenu de cours)
  flag: ESNA_demo_nginx         # flag statique, OU :
  # flag: [ESNA_demo_nginx, esna_demo_nginx]   # plusieurs réponses acceptées (variantes de casse/format), OU :
  # dynamic: true               # flag = préfixe + HMAC(secret, user_id + id), injecté dans le conteneur
  # prefix: ESNA_demo_nginx_
  # qcm: voir 5.4
  max_attempts: null            # null = illimité

hints:
  - { fr: "Regarde le code source de la page", en: "Look at the page source" }

files: [capture.pcapng]       # relatif au dossier du jeu

box: demo-nginx                 # instance à lancer (définie ici ou dans set.yml, partageable entre challenges)
```

Définition d'une **box** (une instance = un ou plusieurs services sur le réseau de l'étudiant) :

```yaml
boxes:
  demo-nginx:
    ttl: 3600
    shared: false               # true = une seule instance pour tous (Splunk…), lancée par un enseignant
    services:
      web:
        image: ctf-demo-nginx   # construite depuis build/ et poussée dans la registry
        env: { FLAG: "{{ flag }}" }   # + ATELIER_FLAGS: "{{ flags_json }}" si la box sert plusieurs flags (§7)
        resources: { memory: 256m, cpus: 0.5, pids: 200 }
        # optionnel, durcissement (rien par défaut : les challenges setuid en ont besoin) :
        # read_only: true             # racine en lecture seule
        # no_new_privileges: true
        # tmpfs:                      # points d'écriture ; toujours nosuid,nodev, noexec sauf exec: true
        #   - { path: /tmp, size: 16m, mode: "1777" }      # mode entre guillemets (sinon lu en entier par YAML)
        #   - { path: /var/lib/mysql, uid: 2005, gid: 2005, mode: "0700" }
        http:                   # optionnel : accès web via Traefik
          port: 80
          route: fqdn           # fqdn | path (ignoré si l'agent est en mode fqdn, voir §6.3)
        tcp:                    # optionnel : port publié dynamiquement sur l'hôte
          - { port: 22, publish: true }
      db:
        image: ctf-demo-mariadb
```

Variables utilisables dans les sujets (elles remplacent `IPSERVER`, `WEBSERVER_URL`, `CHALL_DOCKERNAME`, `{IP_SERVER}`) :
`{{ box.<service>.url }}`, `{{ box.<service>.host }}` (nom DNS sur le réseau de l'étudiant, depuis le xterm),
`{{ box.<service>.tcp.22 }}` (`hôte:port` publié), `{{ platform.url }}`, `{{ platform.host }}`, `{{ user.login }}`.
`box` désigne la box du challenge (sinon celle du jeu) ; les clés sont les noms de **services** (`main` après migration),
jamais le nom de la box, car un tiret y serait lu comme une soustraction par le moteur de gabarits. Dans un texte
contenant du LaTeX, `{{` doit être écrit `{ {`.

### 5.4 QCM

```yaml
validation:
  type: qcm
  question: { fr: "Le message SYN-ACK :" }
  choices:
    - { text: "Est le second message du 3-way handshake", correct: true }
    - { text: "Est la réponse du serveur TCP à un SYN", correct: true }
    - { text: "Est la réponse à un ACK", correct: false }
  multiple: true                # déduit automatiquement s'il y a plusieurs bonnes réponses
  max_attempts: 2
```

Réponse juste = exactement l'ensemble des bonnes réponses cochées.

Les sujets sont **traduits** : chaque texte visible (titre, question, choix, indice) peut s'écrire `{ fr: ..., en: ... }`, et
chaque description existe en `README.fr.md` et `README.en.md`. Si une traduction manque, on affiche le français, et l'interface
enseignant signale les traductions manquantes.

### 5.5 Questionnaire chronométré (timer par catégorie)

Défini dans `set.yml` :

```yaml
quiz:
  duration: 240                 # secondes (4 min en général)
```

Déroulé pour l'étudiant :

1. Il ouvre la page de la catégorie. Seule l'introduction est visible, avec un bouton **« Démarrer »** et la durée.
2. Au démarrage, le serveur **enregistre l'heure de début** pour cet étudiant. Les QCM s'affichent, avec un compte à rebours.
3. Chaque réponse est **enregistrée automatiquement** au fil de l'eau : rien n'est perdu si le navigateur est fermé ou rechargé.
4. L'étudiant clique sur **« Valider le questionnaire »**, ou la validation se fait **automatiquement à la fin du timer**, côté
   serveur et même si la page est fermée. Une marge de quelques secondes absorbe la latence.
5. Une fois le questionnaire validé, les réponses sont **figées**. Les résultats suivent le mode : affichés en atelier,
   « soumis » en examen.

Règles :

- Le compte à rebours affiché n'est qu'indicatif : **c'est le serveur qui fait foi** (heure de début + durée).
- **Une seule tentative** par questionnaire. Depuis l'interface enseignant, on peut **réinitialiser** le questionnaire d'un
  étudiant, ou d'une classe entière. Ses réponses sont alors archivées dans l'historique, et il peut recommencer.
- Le tableau de bord enseignant montre qui a démarré, le temps restant et qui a validé.

Implémentation (`platform/web/app/quiz.py`) :

- Échéance = début + durée, **sans dépasser la fin de l'event** ; démarrage refusé si l'event se termine dans moins de 5 s.
- Grâce de 5 s (`ATELIER_QUIZ_GRACE_SECONDS`) : sauvegardes encore acceptées après l'échéance, puis refus (409).
- Sauvegarde, validation et balayage relisent la tentative **verrouillée** (`SELECT … FOR UPDATE`). « Valider » enregistre
  le formulaire et valide **dans la même transaction** : une sauvegarde automatique plus ancienne ne peut pas s'intercaler.
  Validation idempotente (état vérifié sous verrou).
- Validation automatique : thread du serveur toutes les 5 s (`SKIP LOCKED`, compatible avec plusieurs processus), et
  à toute consultation de la page après l'échéance.
- Les énoncés, les questions et les pièces jointes ne sont accessibles qu'après le démarrage (`/c/<id>` redirige vers la
  page du questionnaire). Après validation en atelier, l'étudiant voit si chaque réponse est juste, jamais la bonne réponse.
- Questions = challenges visibles du jeu (liste de l'event le cas échéant) ; QCM et flags acceptés.
- Une tentative hors event et une par event : les points restent séparés comme pour les autres challenges (§4).
- Réinitialisation : `POST /api/teacher/quiz/reset` (`set_id`, `user_ids` et/ou `class_id`, `event_id`). Les tentatives
  sont archivées (réponses conservées), les points du questionnaire retirés ; une tentative en cours est arrêtée sans
  être corrigée.

### 5.6 Migration

Script unique **`tools/cfg2yml`** (voir son `README.md`) : `challenges.cfg` → `set.yml` + `challenge.yml` + `README.fr.md`.
Par défaut il fait un **essai à blanc** ; `--write` écrit à côté des `challenges.cfg` sans rien effacer ni écraser, `--out`
écrit ailleurs. Les `challenges.cfg` restent en place jusqu'à validation par un développeur.

- Conversion du balisage maison : ligne `.` → ligne vide, `~` → `-`, `__x__` → `**x**`.
- `QCM:` avec des lignes `+`/`-` → `choices`.
- `docker:` (dans `[Intro]` ou dans un challenge) → `box`.
- Les entrées de `challenge-box-provider.cfg` (port, durée) servent à renseigner les boxes.
- Placeholders → nouvelles variables.
- **Les identifiants sont conservés** : `id` = `<jeu>-<section d'origine>`, et la section d'origine est gardée dans `legacy.section`.
- Le texte d'un QCM n'est pas copié dans `question` : le `README` du challenge sert d'énoncé (`question` reste facultatif).
- Un `docker:` sans entrée dans `challenge-box-provider.cfg`, un fichier joint introuvable, un `docker-compose.yml` sans clé
  `docker` (box partagée à déclarer à la main), un flag dynamique (l'image doit lire `$FLAG`) sont signalés dans le rapport.
- Rapport de conversion : sections ambiguës, challenges sans validation, variables non reconnues.

## 6. Instances et réseau

### 6.1 Agent de challenges

Service Python, **un par hôte de challenges**. C'est le **seul** composant qui accède au socket Docker : le serveur web n'y a
pas accès.

API REST interne, authentifiée par un jeton partagé par hôte, idéalement en mTLS :

| Méthode | Rôle |
|---|---|
| `POST /instances` | `{user, box, services, network_policy, ttl, flag}` → crée le réseau de l'étudiant si besoin, puis les conteneurs |
| `GET /instances?user=` | État, URLs, ports publiés, expiration |
| `POST /instances/{id}/extend` | Prolonge la durée de vie |
| `DELETE /instances/{id}` | Arrête l'instance |
| `GET /images` | Liste les images présentes sur l'hôte, avec leur digest (pour repérer les images manquantes ou périmées) |
| `GET /health` | Charge de l'hôte (CPU, RAM, nombre d'instances) |

- Labels Docker : `atelier.user`, `atelier.box`, `atelier.instance`, `atelier.expires` (plus `atelier.scope`,
  `atelier.service`, `atelier.kind`, `atelier.policy`, `atelier.host`, `atelier.url`).
- Une boucle de nettoyage (30 s) arrête les instances expirées et supprime les réseaux vides.
- La base de données reste la référence : le serveur web appelle `POST /reconcile` (à son démarrage puis
  périodiquement) avec la liste des instances et de leurs expirations ; l'agent arrête ce qui n'y figure pas. Entre deux
  appels, l'agent garde les expirations dans un fichier d'état (les labels Docker ne sont pas modifiables).
- `POST /instances` est **idempotent** sur `instance_id` (identifiant attribué par le serveur web).
- L'agent ne fait confiance à personne pour la sécurité des conteneurs : images autorisées par motif et déjà présentes
  (jamais de téléchargement), jamais de mode privilégié, de volume ni de périphérique, ressources bornées.
- Implémentation et API détaillée : `platform/agent/README.md`.
- La règle « 3 instances, la plus ancienne est arrêtée » est appliquée **par le serveur web**, pas par l'agent
  (verrou sur la ligne de l'étudiant + index unique partiel : une seule instance active par étudiant et par box).
- Tous les conteneurs d'un étudiant sont sur le même hôte (`users.host_id`), car son réseau y est.

### 6.2 Politique réseau

Réglage global de la plateforme, qu'un event peut surcharger :

- **`isolated`** : le réseau de l'étudiant est `internal: true` (pas de sortie). Il voit uniquement ses propres instances et
  son xterm.
- **`internet`** : même chose, mais avec accès Internet sortant.

Dans les deux cas, pas de communication entre étudiants. Traefik est relié au réseau de chaque étudiant qui a une instance
web. Les instances partagées sont sur un réseau `shared` relié aux réseaux des étudiants. Elles sont **conçues pour ne pas être
modifiables** par les étudiants : c'est le challenge qui le garantit, pas la plateforme.

### 6.3 Accès web : FQDN et path

- **FQDN** : `https://<instance>-<service>.<hôte>.lab.<domaine>`, avec un DNS wildcard `*.<hôte>.lab.<domaine>` et un
  certificat wildcard obtenu par **challenge DNS-01 via l'API OVH** (géré nativement par Traefik v3).
  À tester sur OVH en priorité.
- **Path** : `https://<hôte>.lab.<domaine>/i/<instance>/<service>/`, pour les applications qui le supportent. C'est le repli
  quand le wildcard n'est pas disponible (sans DNS wildcard).
- **Local / dev** : HTTP, ou certificats auto-signés (mkcert), et un `*.localhost` qui résout sans DNS dans les
  navigateurs : le mode fqdn fonctionne donc aussi en dev.
- **Choix du mode** : `ATELIER_AGENT_ROUTE_MODE`, **fqdn par défaut**. En mode fqdn, tous les services sont routés en
  fqdn, même ceux qui indiquent `route: path`. Le mode path n'est qu'un repli explicite.
- ⚠️ **Isolation entre instances** : seul le mode fqdn donne une origine par instance. En mode path, toutes les instances
  d'un hôte partagent une origine : le JavaScript d'une instance (XSS volontaire, page piégée par un étudiant) peut lire
  les autres instances pour lesquelles le navigateur a un cookie. Le cas grave est celui d'un enseignant qui ouvre les
  instances de plusieurs étudiants. Mesures en mode path, qui réduisent le risque sans l'éliminer :
  - service workers refusés (`/_forward_auth` répond 403 à une requête `Service-Worker: script`), car un service worker
    survivrait à l'onglet et intercepterait les tickets suivants ;
  - en-tête `Service-Worker-Allowed` supprimé des réponses des instances (middleware `atelier-lab-headers@file`) ;
  - cookie limité au chemin `/i/<id>/`, qui ne protège pas contre une lecture same-origin.
- **Contrôle d'accès** : une `ForwardAuth` Traefik vers le serveur web vérifie que le visiteur est le propriétaire de
  l'instance ou un enseignant.
  - ⚠️ Les challenges sont volontairement vulnérables (XSS…). Le cookie de session de la plateforme est donc **limité à
    son propre hôte** : il n'a pas d'attribut `Domain` et n'est jamais envoyé aux instances.
  - L'accès aux instances passe par un **cookie dédié**, signé, valable pour une seule instance, obtenu par une redirection
    via `/_auth`.
  - Idéalement, la plateforme et les labs sont sur deux domaines enregistrables différents. Au minimum, deux **noms
    d'hôte** différents : les cookies ignorent le port (en dev, plateforme `127.0.0.1:8000`, labs `localhost:8080`).
  - Implémenté :
    1. `GET /instances/<id>/open/<service>` (plateforme) : propriétaire ou enseignant → redirection vers
       `<hôte du lab>/_atelier_auth?t=<ticket>` (ticket signé, 60 s, usage unique).
    2. `/_atelier_auth` (routé par Traefik vers le web) : pose le cookie de l'instance, signé, HttpOnly, chemin
       `/i/<id>/` (mode path) ou hôte dédié (mode fqdn).
    3. `/_forward_auth` (ForwardAuth, middleware `atelier-auth@file`) : vérifie le cookie, que l'instance est active et que
       l'utilisateur y a droit (cache de 10 s). Sinon 302 vers l'étape 1 (GET) ou 401. L'instance visée est lue d'abord
       dans le **nom d'hôte**, puis dans le chemin : Traefik route sur l'hôte en mode fqdn, et un chemin `/i/<A>/` ne doit
       pas permettre d'utiliser le cookie de A sur l'hôte de B.
    4. En HTTPS, le cookie porte le préfixe `__Host-` en mode fqdn et `__Secure-` en mode path.
  - Traefik lit les routes des instances auprès de l'agent (`GET /traefik/config`, provider HTTP, toutes les secondes) :
    seul l'agent accède au socket Docker. En-têtes « alias » supprimés à l'entrée (`aliasHeadersStrategy=delete`),
    les backends PHP/CGI des challenges les confondraient avec `X-Forwarded-*`.
  - Traefik relit les fichiers de `platform/traefik/dynamic` quand ils changent, mais pas toujours sous Docker Desktop
    (montage depuis Windows) : y redémarrer `atelier-traefik` après modification.

### 6.4 Ports dynamiques

- Option par service (`tcp.publish: true`).
- L'agent publie le port sur une **plage dédiée** de l'hôte (ex. `20000-29999`, à ouvrir dans le firewall OVH).
- Docker ne publie aucun port pour un conteneur relié seulement à un réseau `internal`. En politique `isolated`, l'agent
  lance donc un **relais TCP** (image de l'agent, utilisateur nobody, lecture seule, aucune capacité), relié au réseau de
  l'étudiant et à un réseau `edge` : c'est lui qui porte le port publié, et il ne joint que son service. Le challenge reste
  sans sortie.
- L'adresse `hôte:port` est affichée dans le sujet.
- Un port publié est **joignable depuis Internet**, sans filtrage par IP : c'est voulu. Pour limiter les abus, le port est
  aléatoire dans la plage et il est fermé à l'expiration de l'instance.

### 6.5 Instances partagées

Définies avec `shared: true`. Elles sont démarrées et arrêtées par un enseignant (ou au début et à la fin d'un event), et ne
comptent pas dans le quota des étudiants.

### 6.6 Terminal (xterm)

- Image `tools/ctf-debian-xterm` (Ubuntu 22.04 + ttyd + outils d'attaque, dont Metasploit Framework), une par étudiant,
  sur son réseau.
- Accès web via FQDN ou path, protégé par la ForwardAuth.
- Ne compte pas dans le quota de 3. Même durée de vie, prolongée automatiquement tant qu'il est utilisé.

## 7. Flags dynamiques

`flag = prefix + HMAC-SHA256(secret_plateforme, user_id + challenge_id)[:16]`

- Le flag est injecté dans le conteneur par variable d'environnement (`FLAG`), que le challenge écrit où il veut, par exemple
  dans un `entrypoint` qui remplace `XXXX`. Dans `set.yml`, le marqueur `{{ flag }}` vaut le flag du challenge **depuis
  lequel la box a été lancée** (laissé tel quel si ce challenge n'a pas de flag dynamique).
- **Box partagée par plusieurs challenges à flag dynamique** (ex. `ctf-metasploit`) : une box n'existe qu'une fois par
  étudiant, quel que soit le challenge qui l'a lancée. Le marqueur `{{ flags_json }}` vaut alors l'objet JSON
  `{challenge_id: flag}` de **tous** les challenges actifs du même jeu qui utilisent cette box, calculés pour l'étudiant ;
  on le place dans une variable dédiée, par convention `ATELIER_FLAGS: "{{ flags_json }}"`, à côté de `FLAG`. L'image
  connaît les `id` de ses challenges et place chaque valeur reçue ; elle ne fabrique jamais un flag (le secret de la
  plateforme n'entre pas dans le conteneur). Limite : 4096 caractères par variable (≈ 40 flags) ; au-delà, le lancement
  échoue proprement.
- Bonnes pratiques côté image : planter les flags puis les retirer de l'environnement avant de lancer les services
  (`/proc/<pid>/environ` d'un processus root reste illisible pour les autres UID), et ne jamais les passer en ligne de
  commande (`/proc/<pid>/cmdline` est lisible par tous).
- Le serveur le recalcule pour valider : rien n'est stocké.
- **Détection du partage** : un flag valide pour un *autre* étudiant déclenche une alerte sur le tableau de bord enseignant.

## 8. Temps réel et résultats

- **Côté étudiant** : score, challenges résolus, classement de la classe ou de l'event (en mode atelier).
- **Côté enseignant**, par event ou par classe, en direct :
  - matrice étudiants × challenges (résolu, tenté, rien) ;
  - score dans le temps ;
  - tentatives ratées récentes, pour repérer qui bloque ;
  - instances actives et charge des hôtes ;
  - alertes de partage de flag.
- **Technique** : SSE, alimenté par PostgreSQL `LISTEN/NOTIFY`. Implémenté :
  - Après chaque réponse enregistrée et chaque instance lancée, arrêtée ou échue, le serveur publie un **signal sans
    données** (`pg_notify`) : type, event, examen ou non, compte. Un thread `LISTEN` par processus le redistribue aux flux
    SSE ouverts (fonctionne donc avec plusieurs processus web) ; il se reconnecte seul et fait alors tout recharger.
  - Chaque flux filtre les signaux de son périmètre, les **regroupe** (2 s enseignant, 5 s étudiant), puis envoie
    `update` ; la page recharge un fragment HTML avec la session de l'utilisateur (`/static/live.js`, sans CDN).
  - Garde-fous : 8 flux par compte et 4000 au total (429), droits revérifiés toutes les 60 s (session révoquée,
    plateforme fermée, examen commencé → `close`), flux limité à 30 min (reconnexion automatique), aucune session SQL
    gardée ouverte par un flux, `--timeout-graceful-shutdown` pour ne pas attendre les flux à l'arrêt.
  - Le classement étudiant ne reçoit **jamais** de signal venant d'un examen.
  - Pages : `/teacher/dashboard` (event et/ou classe ; par défaut l'event en cours) et `/scoreboard`.
  - Panneau de notifications (toutes les pages) : `/notify/stream` ne relaie que les signaux `inst` du compte et les
    signaux `msg` (message d'un enseignant, regroupés 1 s) ; les rechargements sont étalés sur 3 s (`data-live-jitter`)
    pour ne pas recevoir 800 requêtes à la même milliseconde.
- **Export CSV** par event ou par classe : `nom, email, classe, score, nb résolus`, plus le détail par challenge
  (`résolu, horodatage, tentatives`). Implémenté : `/api/teacher/events/<id>/export.csv` (filtrable par `class_id`) et
  `/api/teacher/classes/<id>/export.csv` (activité hors event). UTF-8 avec BOM, horodatages UTC, formules neutralisées.
- **Interface enseignant** (`/teacher`) : plateforme ouverte/fermée et politique réseau, classes (code d'inscription,
  import CSV avec liens affichés une seule fois, liens d'activation et de réinitialisation), events (création,
  modification, suppression, choix des classes, des étudiants et des challenges), réinitialisation des questionnaires,
  tableau de bord. Les heures sont saisies et affichées en **UTC**.

### 8.1 Interface des pages connectées

Trois colonnes (`templates/base.html`, `static/ui.js`, sans dépendance) :

- **Index à gauche, repliable** (état mémorisé dans le navigateur) : profil, terminal (lancer / ouvrir), mes instances,
  liste des challenges par **thème → sujet** avec l'avancement (`2/5`), scores (masqués aux étudiants pendant un
  examen), liens enseignant, à propos, déconnexion.
- **Centre** : la page d'un sujet (`/sets/<id>`) affiche un en-tête (présentation, avancement, instance du sujet,
  sommaire) puis **une cellule pleine largeur par challenge** (énoncé, fichiers, réponse, indices). Une réponse envoyée
  depuis une cellule revient sur la même page, ancrée sur la cellule (`#c-<id>`), avec le résultat. `/c/<id>` reste
  disponible (lien ↗ de chaque cellule). Lisibilité : cellules numérotées, sommaire en pastilles (état de chaque
  challenge), cellules repliables par un clic sur leur titre (tout est déplié à l'ouverture ; « Tout replier / Tout
  déplier » ; un lien vers une cellule la déplie), cours marqués en cyan, saisie `flag>` sur une ligne,
  énoncés limités à 80 caractères par ligne, URL écrites en clair rendues cliquables (`linkify`, sans `mailto:`).
- **Notifications à droite** : instances en cours avec compte à rebours (orange à 10 min, bouton « Prolonger »),
  rechargées à leur arrêt ou expiration ; **messages des enseignants** (table `broadcasts`) destinés à tous, à une classe
  ou aux inscrits d'un event, affichés 1 h à 72 h, masquables par l'étudiant, retirables par l'enseignant depuis
  `/teacher`. Le texte est échappé (aucun HTML).
- Fichiers statiques servis avec l'empreinte de leur contenu (`?v=…`, cache d'un an) : une nouvelle version n'est jamais
  masquée par le cache du navigateur.
- **Thème sombre « terminal »** (`static/style.css`) : polices système à chasse fixe pour les titres et le menu, vert
  phosphore et cyan, aucune police ni image externe. Fond noir avec deux nappes de vagues grises très discrètes (SVG en
  ligne) qui glissent lentement (`transform` seul ; arrêtées si `prefers-reduced-motion`).
- **Mobile d'abord** : sous 700 px, barre du haut avec un menu en tiroir (☰, fermé à chaque page, Échap le ferme),
  notifications compactes et masquées s'il n'y a rien, cibles tactiles de 44 px, champs en 16 px (pas de zoom iOS),
  tableaux défilants. De 700 à 1100 px (tablette), index à gauche et notifications au-dessus du contenu ; au-delà,
  trois colonnes.

## 9. Données et conservation

- Conservation **1 an** des données personnelles.
- **Archivage annuel** (commande CLI ou bouton) : export des events, classes et résultats (JSON + CSV), puis anonymisation ou
  suppression des comptes de plus d'un an.

## 10. Choix techniques

| Domaine | Choix |
|---|---|
| Serveur web | Python 3.12+, **FastAPI**, SQLAlchemy 2 + Alembic, **PostgreSQL 16** |
| Interface | Pages générées côté serveur (Jinja2) + **htmx** + Alpine.js + Chart.js + KaTeX + rendu Markdown. Tout est **embarqué**, sans CDN. |
| i18n | FR et EN, fichiers gettext pour l'interface, `README.<lang>.md` pour les contenus (repli sur le FR) |
| Temps réel | SSE + `LISTEN/NOTIFY` |
| Instances | Agent Python (SDK `docker`) par hôte |
| Reverse proxy | **Traefik v3**, provider **HTTP** (routes servies par l'agent : Traefik n'a pas accès au socket Docker) + configuration fichier, ACME DNS-01 OVH |
| Images | Construites en local, transférées par `docker save \| ssh … docker load` (`tools/push_images`) : seulement si l'identifiant diffère de celui de l'hôte. Plateforme étiquetée par l'identifiant de l'image (jamais `latest`) |
| Git | Dépôt de travail monté dans le conteneur web. Lecture seule de l'état git (`git status`/`diff`) : pas de commit |
| Email | SMTP configurable (`.env`), facultatif : sans SMTP, les liens d'activation se copient à la main |
| Déploiement | Dev : `platform/compose/` (un fichier pour le web, un pour l'agent). Prod mono-hôte : `deploy/prod/docker-compose.yml` piloté par `deploy/deploy.py` depuis le PC (SSH) ; `.env` généré **sur l'hôte** (jamais commité ni affiché) |

Arborescence du code proposée :

```
platform/
  web/          # FastAPI, templates, statiques, migrations Alembic
  agent/        # agent de challenges
  traefik/      # configuration statique et dynamique v3
  compose/      # docker-compose.web.yml, docker-compose.agent.yml, env.default
tools/cfg2yml/  # migration
challs/         # contenus (source de vérité)
```

### 10.1 Production (mono-hôte)

Mise en œuvre dans `deploy/` (voir `deploy/README.md`) :

- **Hôte** : `deploy/host/setup-host.sh`, idempotent, lancé par SSH sur une Ubuntu 24.04 vierge. Il installe Docker CE
  avec `default-address-pools` `10.128.0.0/10` en /24 (un réseau par étudiant), `userland-proxy: false` et
  `live-restore`. Il configure aussi les sysctl (`vm.max_map_count` pour ELK, inotify, conntrack), UFW (22, 80, 443,
  20000-29999), fail2ban sur sshd, et un `pg_dump` quotidien conservé 14 jours. sshd n'est pas modifié.
- **Noms** : la plateforme est sur `ctf.<domaine>` ; l'apex et `www` redirigent vers elle. Les instances sont sur
  `<instance>-<service>.<domaine>`, avec un seul certificat `<domaine>` + `*.<domaine>` obtenu par ACME DNS-01 OVH,
  déclaré au niveau de l'entrypoint `websecure`. Les clés API OVH sont limitées à la zone.
- **Exposition** : seuls Traefik (80 → 443, 443) et les relais TCP sont publiés. Web, base et agent restent sur les
  réseaux Docker internes. Les ports publiés par Docker contournent UFW : ne rien publier d'autre.
- **HSTS** : uniquement sur l'hôte de la plateforme, sans `includeSubDomains`.
- **Proxy** : uvicorn lit `X-Forwarded-For` (`--proxy-headers`, `FORWARDED_ALLOW_IPS=*`). C'est sûr parce que seul
  Traefik joint le port 8000 et qu'il réécrit ces en-têtes.

## 11. Plan de livraison

1. **Socle** : modèle de données, authentification (création de compte avec code de classe, import CSV, liens d'activation,
   email), classes, rendu des challenges (Markdown, LaTeX, FR/EN), flags statiques, QCM, questionnaire chronométré, migration
   `cfg2yml` sur `challs/`.
2. **Instances** : agent, xterm, Traefik v3 (mode fqdn sur `*.localhost` en dev), une seule machine. Quota de 3, durée de vie, prolongation,
   politique réseau.
3. **Events et résultats** : modes atelier et examen, tableau de bord temps réel, classement filtrable, export CSV.
4. **Édition** : éditeur web, indicateur de modification, diff, export du patch, annulation des modifications locales.
5. **Production** : FQDN wildcard et ACME OVH, ForwardAuth, ports dynamiques, deuxième hôte et `tools/push_images`, flags
   dynamiques, archivage.

## 12. Questions ouvertes

Aucune pour l'instant.

Questions tranchées :

- **v0.2** : résultat des flags en examen, re-soumission des QCM, distribution des comptes, classement hors event, workflow git
  et images, ports publics, traduction des sujets, timer par catégorie.
- **v0.3** : une seule tentative au questionnaire chronométré (réinitialisable par un enseignant), instances partagées non
  modifiables par conception, export des éditions sous forme de patch.
