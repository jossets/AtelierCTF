# CLAUDE.md — Atelier `ctf-metasploit`

Reprise de travail (handoff). Cet atelier pédagogique apprend à des étudiants d'IUT R&T à
utiliser `msfconsole` et `nmap` contre **une instance de laboratoire isolée**. Le but est qu'ils
manipulent les fonctionnalités de l'outil (recherche de modules, options, charges utiles, sessions,
jobs, post-exploitation) avec un minimum de consignes, pour se les approprier.

Contexte général : voir le `CLAUDE.md` racine et `docs/specs.md` (format des challenges §5, injection
du flag §5.3/§9, agent et réseau §6). Répondre en **français**. Branche de travail :
**`feat/ctf-metasploit-lab`** (jamais `main`).

## État au moment du handoff

**Les 7 étapes sont faites et testées réellement** (sondes depuis un conteneur client, vrai `msfconsole`
via `tools/ctf-debian-xterm`, puis suite `tests/` automatisée — jamais de simple `socket.connect()` ni de
résultat deviné). L'image **`ctf-metasploit-lab:0.2.0`** se construit et tourne sous les contraintes de
la spec (`read_only`, `no-new-privileges`, réseau interne), **via l'agent réel**. Reste à faire : voir
« Suite » en bas de ce fichier (déploiement/validation prod, pas de travail de code identifié).

Tout le nouveau code vit dans `build/`. L'ancienne proposition externe a été écartée dans
`build_sav/proposition/` (ne pas la suivre ; stubs non fonctionnels, vieux format). `build_sav/` garde
aussi l'émulateur vsftpd d'origine. `challenge-vsftpd-234/` (flag dynamique, préfixe
`ESNA_metasploit_vsftpd_`) reste la base du challenge d'exploitation vsftpd — **ne pas toucher à son id
ni à son flag**.

### Ce qui marche (vérifié)

- **Superviseur** [`build/supervisor.py`] : démarre en root, recopie les modèles dans les tmpfs (voir
  « read_only » plus bas), **plante les flags** (`plant_flags`), **efface `FLAG`/`ATELIER_FLAGS` de
  l'environnement**, ouvre les ports canoniques (21, 22, 80, 6667) et transmet chaque socket déjà
  ouvert au service, lancé sous son UID dédié (sans groupe secondaire). Relance un service tué (backoff),
  arrêt propre sur SIGTERM (≈1 s). MariaDB démarré en premier puis attendu (`mariadb-admin ping`).
- **FTP** [`build/services/ftp/server.py`], port 21 (uid `ftp` 2000) : bannière `220 (vsFTPd 2.3.4)`,
  login anonyme (`USER anonymous`/`ftp` + mot de passe quelconque → 230), `PASV` **et** `EPSV`,
  `LIST`/`NLST`, `RETR` (anti-remontée d'arborescence) servant `/srv/ftp` ; **porte dérobée** : un `USER`
  contenant `:)` ouvre un `/bin/sh` sur le port 6200 (fenêtre 30 s), uid `ftp`, sans `-i`.
- **SSH** [`build/services/ssh/server.py`], port 22 (uid `ssh` 2006) : identification
  `SSH-2.0-OpenSSH_7.2p2 Ubuntu-4ubuntu2.10`. **Changé à l'étape 6** : `nmap -sV` ne lit que la
  bannière, mais `auxiliary/scanner/ssh/ssh_version` (Metasploit 6.4) mène un vrai échange de clés avant
  d'afficher la version — ajout de `paramiko` (clé RSA en mémoire, toute authentification refusée,
  20 clients simultanés au plus). Vérifié avec le vrai module.
- **HTTP** [`build/services/http/server.py`], port 80 (uid `www` 2004) : `http.server`, en-tête
  `Server: Apache/2.4.54`. `/` = accueil « Boutique Réseau » ; `/backup/` = **leurre** (pas de flag) ;
  `/hidden/` **sans** `index.html` → listing activé qui révèle `flag.txt` et `note.txt`.
- **IRC** [`build/services/irc/server.py`], port 6667 (uid `irc` 2001) : annonce `Unreal3.2.8.1`
  (enregistrement NICK/USER, réponse `VERSION` → `351`) ; **porte dérobée** : toute ligne commençant par
  `AB;` voit son reste exécuté via `/bin/sh -c`, uid `irc`, détachée (sans enregistrement préalable).
- **MySQL/MariaDB réel**, port 3306 (uid `mysql` 2005) : base `boutique` (`clients`, `commandes`,
  `secrets`), compte faible **`admin:password`** en lecture seule **sans privilège `FILE`** (ni
  `LOAD_FILE`, ni `INTO OUTFILE`), root en socket local uniquement, pas de compte anonyme. Config
  [`build/mysql/99-atelier.cnf`], init [`build/mysql/init.sql`].

### Flags (état actuel)

Étape 5 faite (chemin B). Le web remplit le marqueur **`{{ flags_json }}`** avec le JSON
`{challenge_id: flag}` de tous les challenges dynamiques actifs du jeu qui utilisent la box
(`box_flags`/`render_env` dans `platform/web/app/instances.py`, spec §7) ; l'agent n'a pas changé.
`read_flags`/`plant_flags`/`plant_sql_flag` dans [`build/supervisor.py`] placent chaque valeur, chaque
fichier **lisible par le seul UID de son service**. **Les `challenge.yml` de l'étape 6 doivent reprendre
exactement ces id** (table `FILE_SLOTS` + `SQL_ID`) :

| id de challenge (à créer étape 6, sauf vsftpd) | Capture | Emplacement |
|---|---|---|
| `ctf-metasploit-ftp-anonymous` | FTP anonyme (RETR) | `/srv/ftp/flag.txt` `0400 ftp` |
| `ctf-metasploit-vsftpd-234` (existant) | shell vsftpd (:) → 6200) | `/home/ftp/flag.txt` `0400 ftp` |
| `ctf-metasploit-http-hidden` | listing `/hidden/` | `/var/www/html/hidden/flag.txt` `0400 www` |
| `ctf-metasploit-unrealircd` | shell IRC (`AB;`) | `/home/irc/flag.txt` `0400 irc` |
| `ctf-metasploit-mysql` | `admin:password` | `boutique.secrets`, ligne `flag` (+ un leurre `api_key_paiement`) |

- Valeurs validées (`[A-Za-z0-9_.:{}-]{1,300}`), id inconnus ignorés, rien de journalisé hormis les id ;
  capture sans flag → `flag_non_configure_pour_ce_challenge`.
- **Repli sans `ATELIER_FLAGS`** : `FLAG` ne va **qu'à** la capture vsftpd (le planter partout le rendrait
  lisible par FTP anonyme) ; les autres reçoivent la valeur de remplacement.
- SQL inséré via root socket **par stdin** (pas d'argv, `/proc/*/cmdline` lisible par tous), après
  `wait_mariadb` et **avant** le démarrage des autres services.
- **Vérifié** (conteneur `read_only` + tmpfs, sondes depuis un client) : les 5 captures donnent chacune leur
  flag (RETR, HTTP, `SELECT` admin, porte IRC, porte vsftpd) ; `FLAG` du lanceur ignoré quand
  `ATELIER_FLAGS` est présent ; un shell `irc` ne lit ni `/home/ftp`, ni `/srv/ftp`, ni `/hidden` ; aucun
  `/proc/*/environ` lisible ou contenant un flag depuis ce shell ; repli mono-flag OK. Tests web :
  `test_box_receives_all_dynamic_flags_of_its_challenges`, `test_box_flags_too_long_fails_cleanly`.

**Agent** : un service peut désormais demander `read_only`, `no_new_privileges` et `tmpfs` (spec §5.3,
`platform/agent/README.md`). Vérifié en lançant `ctf-metasploit-lab:0.2.0` **par l'orchestrateur** avec la
liste de tmpfs ci-dessous : tout démarre, flags plantés, racine en lecture seule. Les tmpfs posés par
l'agent sont `noexec,nosuid,nodev` : ça ne gêne pas la cible.

### read_only : modèles recopiés dans des tmpfs au démarrage

La cible tourne en `read_only`. Tout point d'écriture est un **tmpfs** ; le contenu non secret est
construit dans un **modèle en lecture seule** (`/opt/*-seed`) que le superviseur recopie au démarrage
(`seed_dir`, `seed_datadir`) avant de planter les flags. Liste des tmpfs (reprise dans
[`build/docker-compose.yml`], **à reproduire dans l'agent/`set.yml` à l'étape 6**) :

```
/tmp  /run/mysqld  /var/lib/mysql  /home/ftp  /home/irc  /srv/ftp  /var/www/html/hidden
```

Détails image : [`build/Dockerfile`]. UID figés : `ftp` 2000, `irc` 2001, `www` 2004, `mysql` 2005,
`ssh` 2006. **Aucun binaire setuid/setgid** (la construction échoue sinon ; l'outil PAM de MariaDB est
retiré). Base MySQL construite dans `/opt/mysql-seed`, FTP dans `/opt/ftp-seed`, `/hidden/` dans
`/opt/http-seed/hidden`.

### Reconstruire et tester (dev : Metasploit absent, valider depuis le xterm/Kali)

```
docker build -t ctf-metasploit-lab:0.2.0 build/
# puis lancer avec les tmpfs ci-dessus (voir build/docker-compose.yml) et -e FLAG=... ,
# et sonder depuis un conteneur client sur un réseau --internal.
```

## Décisions figées

1. **Périmètre** : FTP, SSH, HTTP, IRC émulés en Python + **MariaDB réel**. SMB et DistCC abandonnés.
2. **Deux cibles donnant une session** : vsftpd 2.3.4 (→ 6200) et UnrealIRCd 3.2.8.1 (`AB;`).
3. **Une seule instance partagée** : l'étudiant lance **une** box `ctf-metasploit`, tous les challenges
   la visent par `{{ box.main.host }}`. Pas de publication de port sur l'hôte.
4. **Validation mixte** : captures **dynamiques** (chemin B) ; **réponse à taper** pour « version /
   chemin de module ».
5. **Injection des flags : chemin B retenu** — `ATELIER_FLAGS` (JSON `{challenge_id: flag}`) injecté à
   côté de `FLAG` (compatibilité mono-flag conservée). Le script de démarrage **place** les valeurs
   reçues, ne les **fabrique jamais** (le secret plateforme n'entre pas dans le conteneur).
6. **Propositions validées par l'utilisateur** :
   - **Resserrer à ~12 challenges** : fusionner `/hidden/` + `/backup/` en un seul challenge d'énumération
     HTTP (`/backup/` reste un leurre), et **garder** l'étape sessions/post-exploitation.
   - **Le flag « lisible seulement avec Meterpreter » (N5) n'est pas réalisable** : un shell simple et une
     session Meterpreter tournent sous le **même UID** et lisent les mêmes fichiers. **Remplacer** par
     une **question à réponse** ou un flag obtenu via un **module de post-exploitation lancé depuis une
     session** (pas par simple lecture de fichier).

## Architecture cible (rappel)

| Service | Port | Modules MSF visés | Challenges |
|---|---|---|---|
| FTP | 21 (+6200) | `ftp_version`, `ftp_anonymous`, `exploit/unix/ftp/vsftpd_234_backdoor` | `ftp-anonymous` (dynamique), `vsftpd-module` (réponse), `vsftpd-234` (dynamique) |
| SSH | 22 | `auxiliary/scanner/ssh/ssh_version` | `ssh-version` (réponse) |
| HTTP | 80 | `http_version`, `dir_scanner` | `http-version` (réponse), `http-hidden` (dynamique) |
| IRC | 6667 | recon IRC, `exploit/unix/irc/unreal_ircd_3281_backdoor` | `irc-module` (réponse), `unrealircd` (dynamique) |
| MySQL | 3306 | `mysql_login`, `admin/mysql/mysql_sql` | `mysql-module` (réponse), `mysql` (dynamique, table `boutique.secrets`) |
| (tous) | — | `portscan/tcp`, `shell_to_meterpreter` | `portscan` (QCM), `shell-to-meterpreter` (réponse) |

## Reste à faire

### Étape 5 — Injection multi-flags (chemin B) — **faite** (voir « Flags » plus haut)

### Étape 6 — `set.yml` + 12 `challenge.yml` / READMEs — **faite**

- `set.yml` : box `ctf-metasploit` sur `ctf-metasploit-lab:0.2.0`, service `main`, `http: {port: 80,
  route: path}`, env `{ FLAG: "{{ flag }}", ATELIER_FLAGS: "{{ flags_json }}" }`, `read_only: true`,
  `no_new_privileges: true`, la liste de 7 `tmpfs` (modes entre guillemets). `legacy.cfg` gardé. L'ancien
  `docker-compose.yml` racine (image mono-service `ctf-metasploit-vsftpd`, périmée) **supprimé** :
  `build/docker-compose.yml` est le seul compose de dev, à jour.
- **12 challenges** (`challenge-<nom>/{challenge.yml,README.fr.md,README.en.md}`, tous `box:
  ctf-metasploit`, `category: TrainingMetasploit`), ordre croissant par `order` (10 à 120) :
  reconnaissance (`ssh-version`, `http-version` — réponse, `portscan` — QCM multi-réponses) ; FTP
  (`ftp-anonymous` — dynamique, `vsftpd-module` — chemin de module, `vsftpd-234` — existant, dynamique) ;
  HTTP (`http-hidden` — dynamique, fusion `/hidden/`+`/backup/`) ; IRC (`irc-module` — chemin de module,
  `unrealircd` — dynamique) ; MySQL (`mysql-module` — chemin de module, `mysql` — dynamique) ;
  post-exploitation (`shell-to-meterpreter` — chemin de module `post/multi/manage/shell_to_meterpreter`,
  remplace le N5 jugé irréalisable). `challenge-vsftpd-234/challenge.yml` **inchangé** (id, flag), `order`
  seul mis à jour (60).
- **Toutes les réponses « à taper » et tous les modules vérifiés contre la vraie cible, avec le vrai
  `msfconsole` de `tools/ctf-debian-xterm:latest`** (pas de valeur inventée) :
  - `nmap -sV` : `vsftpd 2.3.4` (21), `OpenSSH 7.2p2 Ubuntu 4ubuntu2.10` (22), `Apache httpd 2.4.54` (80),
    `MySQL 5.5.5-10.11.19-MariaDB…` (3306), **`UnrealIRCd` sans numéro de version** (6667, confirmé — la
    hint du challenge `irc-module` le signale).
  - `auxiliary/scanner/ssh/ssh_version` → `OpenSSH 7.2p2` ; `auxiliary/scanner/http/http_version` →
    `Apache/2.4.54` (réponses attendues = sortie exacte du module).
  - `auxiliary/scanner/portscan/tcp` (1-10000) → 21, 22, 80, 3306, 6667 ouverts (6200 fermé tant que la
    porte dérobée n'est pas déclenchée : cohérent avec le QCM).
  - `auxiliary/scanner/ftp/ftp_anonymous` (renommé depuis `.../ftp/anonymous`, Metasploit redirige) +
    `ftp -n` → flag FTP anonyme lu.
  - `search vsftpd`/`search unrealircd` → chemins de module confirmés tels qu'écrits dans les
    `challenge.yml`.
  - `exploit/unix/ftp/vsftpd_234_backdoor` et `exploit/unix/irc/unreal_ircd_3281_backdoor`, les deux avec
    `PAYLOAD cmd/unix/reverse_python` + `LHOST eth0` → shell, flag lu dans le dossier personnel.
  - `auxiliary/scanner/mysql/mysql_login` (admin/password) puis `auxiliary/admin/mysql/mysql_sql` →
    flag + leurre (`api_key_paiement`) lus dans `boutique.secrets`.
  - `post/multi/manage/shell_to_meterpreter` (`PLATFORM_OVERRIDE python`, `PAYLOAD_OVERRIDE
    python/meterpreter/reverse_tcp`) sur le shell vsftpd → session Meterpreter Python. Sur IRC, encore
    plus direct : le payload `cmd/unix/python/meterpreter/reverse_tcp` donne Meterpreter **dès
    l'exploit**, `sysinfo`/`getuid`/lecture du flag confirmés en session.
  - `post/linux/gather/enum_network`, `post/linux/gather/checkvm` tournent mais signalent une plate-forme
    incompatible (`unix` au lieu de `linux` détecté par Meterpreter Python) — pas utilisés dans les
    énoncés, à noter si un futur module post-exploitation est ajouté.
- Pipeline flags vérifié de bout en bout **sans Docker** (`box_plan`/`box_flags`/`render_env` sur le vrai
  `challs/`, puis `InstanceCreate.model_validate` côté agent) : les 5 id dynamiques résolus correspondent
  exactement aux `FILE_SLOTS`/`SQL_ID` du superviseur.
- `sync_challenges` sur le vrai `challs/` : 123 créés, 0 erreur (était 112 ; test de non-régression
  `test_sync_real_challs` mis à jour : 17 + 106).

### Étape 7 — Tests + documentation — **faite**

- **`tests/` (pytest, `docker` + `pytest` déjà installés globalement, pas de venv dédié, même convention
  que `tools/cfg2yml/tests`)** : démarre la vraie cible (mêmes contraintes `read_only`/tmpfs/
  `no-new-privileges` que `build/docker-compose.yml`) + un petit conteneur compagnon sur le même réseau
  Docker (`conftest.py`), et teste réellement chaque protocole. **28 tests, stables sur 3 exécutions** :
  `test_ftp.py` (bannière, anonyme LIST/RETR + anti-remontée d'arborescence, porte dérobée bind-shell
  6200 + UID + cloison + `/proc/*/environ`), `test_http.py` (en-tête, `/backup/` leurre, `/hidden/` +
  flag), `test_irc.py` (VERSION, porte dérobée sans enregistrement préalable + UID + cloison, via un
  fichier-marqueur relu en root — la porte dérobée n'a pas de canal de sortie), `test_mysql.py` (login,
  mot de passe refusé, table `secrets`, pas de privilège `FILE`), `test_isolation.py` (lecture seule,
  aucun setuid, UID distincts), `test_fallback.py` (non-régression étape 5 : repli `FLAG` seul).
  - ⚠️ **Piège rencontré** : `cap_drop=["ALL"]` sur la cible (par analogie avec le relais de l'agent) casse
    le démarrage — `PermissionError` sur `/opt/mysql-seed` : même root a besoin de `CAP_DAC_OVERRIDE`/
    `CAP_CHOWN`/`CAP_NET_BIND_SERVICE` pour `plant_flags`/`seed_dir` et les ports < 1024. Les capacités par
    défaut sont gardées, conforme à la spec §6.1 (seul le relais TCP, pas un challenge, perd ses capacités).
  - ⚠️ **FTP passif injoignable depuis l'hôte Windows via un port publié** : `PASV` annonce l'IP de la
    cible *sur le réseau Docker*, pas `127.0.0.1` — NAT classique. Résolu avec le conteneur compagnon
    (`Target.prober`, même image, `sleep infinity`) : LIST/RETR s'exécutent depuis lui, en `exec_run`.
  - ⚠️ **Lignes IRC coalescées** : les deux `NOTICE AUTH` d'accueil arrivent parfois dans le même paquet
    TCP ; lire ligne par ligne (`recvline` appelé deux fois) en perd une par intermittence. Corrigé en
    accumulant jusqu'à deux lignes avant de continuer (`irc_connect`), comme le faisait déjà
    `irc_register` pour les trois lignes de bienvenue.
- **`tests/msfconsole-checklist.md`** : commandes par module, **toutes exécutées** contre la cible avec le
  vrai `msfconsole` de `tools/ctf-debian-xterm:latest` (disponible en dev cette fois, contrairement à
  l'hypothèse de départ de cette section) — pas de « à valider manuellement » pour un résultat déjà
  observé. Inclut les deux surprises déjà notées à l'étape 6 (SSH : vrai échange de clés avec
  `ssh_version` ; IRC : pas de numéro de version via `nmap -sV`) et une troisième : `shell_to_meterpreter`
  a besoin de `PLATFORM_OVERRIDE python`/`PAYLOAD_OVERRIDE python/meterpreter/reverse_tcp` (sinon tente
  une évolution Linux native qui échoue silencieusement plus tard sur les modules post-Linux).
- **`tests/README.md`** : comment lancer la suite, tableau fichier → ce qu'il couvre.
- Guide étudiant : déjà à jour depuis l'étape 6 (`README.fr.md`/`README.en.md` du jeu), vérifié qu'aucun
  flag n'y apparaît (seulement des préfixes et des exemples de commandes).
- Non-régression : suites `platform/web` (176) et `platform/agent` (25) toujours vertes.

## Suite (hors code, pas de travail identifié ici)

- Validation en conditions de prod (OVH, Traefik v3, DNS-01) : voir `docs/specs.md` §10.1, hors périmètre
  de cet atelier spécifiquement.
- Si une mise à jour de l'image `ctf-debian-xterm` (nouvelle version de Metasploit) casse un module cité
  ici, rejouer `tests/msfconsole-checklist.md` et mettre à jour les réponses « à taper » si un format de
  sortie a changé — ça s'est déjà produit deux fois pendant cet atelier (`ftp/anonymous` renommé, SSH
  nécessitant un vrai échange de clés).

## Conventions (rappel)

- Challenges volontairement vulnérables : **ne pas « corriger »** les comportements prévus.
- Ne pas toucher aux flags ni aux identifiants de challenge existants.
- Images Docker : tags figés, pas de `latest`.
- Scripts bash / fichiers lus dans les conteneurs : fins de ligne **LF** (vérifié sur `build/`).
- Pas de secrets commités. Commits et PR **seulement sur demande**, sur la branche dédiée.
- Modèle : **Opus 5.5 / high** pour les étapes 5 (sécurité) et l'ajout `read_only`/`tmpfs` à l'agent ;
  **Sonnet 5.5 / medium** pour 6 et 7 (contenu courant). **Les 7 étapes sont faites** — ceci reste pour la
  prochaine tâche sur cet atelier (correction de bug, nouveau challenge…). Signaler en une ligne, avant
  de commencer, si le modèle actif diffère.
