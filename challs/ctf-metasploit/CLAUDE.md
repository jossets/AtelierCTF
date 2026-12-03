# CLAUDE.md — Atelier `ctf-metasploit`

Reprise de travail (handoff). Cet atelier pédagogique apprend à des étudiants d'IUT R&T à
utiliser `msfconsole` et `nmap` contre **une instance de laboratoire isolée**. Le but est qu'ils
manipulent les fonctionnalités de l'outil (recherche de modules, options, charges utiles, sessions,
jobs, post-exploitation) avec un minimum de consignes, pour se les approprier.

Contexte général : voir le `CLAUDE.md` racine et `docs/specs.md` (format des challenges §5, injection
du flag §5.3/§9, agent et réseau §6). Répondre en **français**. Branche de travail :
**`feat/ctf-metasploit-lab`** (jamais `main`).

## État au moment du handoff

**Étapes 1 à 5 implémentées et testées réellement** (sondes depuis un conteneur client, pas de simple
`socket.connect()`). L'image **`ctf-metasploit-lab:0.2.0`** se construit et tourne sous les contraintes
de la spec (`read_only`, `no-new-privileges`, réseau interne). Reste : **étapes 6, 7**.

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
- **SSH** [`build/services/ssh/server.py`], port 22 (uid `ssh` 2006) : bannière
  `SSH-2.0-OpenSSH_7.2p2 Ubuntu-4ubuntu2.10`, identification seule.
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

| Service | Port | Modules MSF visés | Flag |
|---|---|---|---|
| FTP | 21 (+6200) | `auxiliary/scanner/ftp/ftp_version`, `.../ftp/anonymous`, `exploit/unix/ftp/vsftpd_234_backdoor` | dynamiques, `0400 ftp:ftp` : anonyme + home |
| SSH | 22 | `auxiliary/scanner/ssh/ssh_version` | réponse (version) |
| HTTP | 80 | `auxiliary/scanner/http/http_version`, `dir_scanner` | dynamique, `0400 www:www` (`/hidden/`) |
| IRC | 6667 | recon IRC, `exploit/unix/irc/unreal_ircd_3281_backdoor` | dynamique, `0400 irc:irc` (home) |
| MySQL | 3306 | `.../mysql/mysql_version`, `mysql_login`, `admin/mysql/mysql_enum`, `mysql_sql` | dynamique (table `boutique.secrets`) |

## Reste à faire

### Étape 5 — Injection multi-flags (chemin B) — **faite** (voir « Flags » plus haut)

### Étape 6 — `set.yml` + ~12 `challenge.yml` / READMEs — **Sonnet 5.5 / medium**

- `set.yml` : box `ctf-metasploit` sur `ctf-metasploit-lab:0.2.0`, service `main`, env
  `{ FLAG: "{{ flag }}", ATELIER_FLAGS: "{{ flags_json }}" }`. Challenges dynamiques avec les **id du
  tableau « Flags »** (préfixes libres, sauf vsftpd : `ESNA_metasploit_vsftpd_`). **Reproduire la liste des tmpfs + `read_only` +
  `no-new-privileges`** au format set.yml : `read_only: true`, `no_new_privileges: true`,
  `tmpfs: [{path: /tmp, size: 16m, mode: "1777"}, {path: /run/mysqld, uid: 2005, gid: 2005},
  {path: /var/lib/mysql, size: 256m, uid: 2005, gid: 2005, mode: "0700"}, …]` (**mode entre guillemets**). Pas de port publié. Route HTTP Traefik
  facultative. Garder `legacy.cfg`. **Réconcilier** `challenge-vsftpd-234/docker-compose.yml` (qui build
  encore l'ancienne image mono-service) avec la nouvelle image unique.
- Challenges (format plateforme : `challenge.yml` + `README.fr.md` + `README.en.md`, `box: ctf-metasploit`,
  READMEs courts) selon N1→N5. Flags « réponse » (chaînes exactes, **à vérifier sur une install
  Metasploit de référence, ne rien inventer**) : `vsFTPd 2.3.4`, `OpenSSH 7.2p2`, `Apache/2.4.54`,
  `UnrealIRCd 3.2.8.1`, `exploit/unix/ftp/vsftpd_234_backdoor`, `exploit/unix/irc/unreal_ircd_3281_backdoor`.
  ⚠️ L'émulateur IRC annonce la chaîne `Unreal3.2.8.1` : **vérifier ce que `nmap -sV` et les modules en
  déduisent** avant de figer la réponse attendue. Documenter une charge utile qui marche
  (`cmd/unix/reverse_python`, Python présent ; `LHOST eth0`), comme le README vsftpd existant.

### Étape 7 — Tests + documentation — **Sonnet 5.5 / medium**

- Suite `tests/` qui démarre le conteneur et teste **réellement** chaque protocole (bannières, RETR
  anonyme, `/hidden/`, requête MySQL aboutie, les deux portes dérobées, la cloison par UID). S'inspirer
  des sondes de dev.
- Checklist de commandes `msfconsole -q -x` à exécuter depuis le xterm/Kali. **Metasploit absent du dev :
  ne pas marquer PASS un test non exécuté**, indiquer « à valider manuellement ».
- README à jour + guide étudiant **sans dévoiler les flags**.

## Conventions (rappel)

- Challenges volontairement vulnérables : **ne pas « corriger »** les comportements prévus.
- Ne pas toucher aux flags ni aux identifiants de challenge existants.
- Images Docker : tags figés, pas de `latest`.
- Scripts bash / fichiers lus dans les conteneurs : fins de ligne **LF** (vérifié sur `build/`).
- Pas de secrets commités. Commits et PR **seulement sur demande**, sur la branche dédiée.
- Modèle : **Opus 5.5 / high** pour l'étape 5 (sécurité) ; **Sonnet 5.5 / medium** pour 6-7 (contenu
  courant). Signaler en une ligne, avant de commencer, si le modèle actif diffère.
