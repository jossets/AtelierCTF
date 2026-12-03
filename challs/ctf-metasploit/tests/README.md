# Tests de `ctf-metasploit`

Démarre la vraie cible (`ctf-metasploit-lab:0.2.0`) sous les mêmes contraintes que la plateforme (`read_only`,
tmpfs, `no-new-privileges`, voir `build/docker-compose.yml` et `set.yml`) et sonde chaque protocole réellement —
pas de simple `socket.connect()`. S'appuie sur un petit conteneur compagnon, sur le même réseau Docker que la
cible, pour le FTP passif (LIST/RETR) : son IP annoncée par `PASV` est celle de la cible *sur ce réseau*, injoignable
depuis l'hôte via un port publié (NAT), mais directe pour un conteneur du même réseau (voir `conftest.py`).

```bash
docker build -t ctf-metasploit-lab:0.2.0 build/   # une fois, ou après toute modification de build/
pip install pytest docker                          # si absents
python -m pytest challs/ctf-metasploit/tests -v
```

Ignorée (pas en échec) si Docker est indisponible ou si l'image n'est pas construite. Chaque test démarre un
conteneur (`target`, partagé par la plupart des tests d'un fichier ; `fresh_target`, un par test, pour un
environnement différent) et son conteneur sonde, tous deux nettoyés après coup — y compris si un test échoue.

| Fichier | Couvre |
|---|---|
| `test_ftp.py` | Bannière, accès anonyme (LIST/RETR, anti-remontée d'arborescence), porte dérobée (bind shell 6200, UID, cloison) |
| `test_http.py` | En-tête serveur, `/backup/` (leurre), `/hidden/` (listing + flag) |
| `test_irc.py` | Identification/VERSION, porte dérobée (UID, sans enregistrement préalable, cloison) |
| `test_mysql.py` | Connexion `admin`, mot de passe refusé, table `secrets`, absence du privilège `FILE` |
| `test_isolation.py` | Racine en lecture seule, aucun binaire setuid/setgid, UID distincts par service |
| `test_fallback.py` | Repli sans `ATELIER_FLAGS` (étape 5) : `FLAG` seul va au flag vsftpd, pas aux autres |

Les flags de test (`conftest.FLAGS`) sont fixes et distincts du préfixe `ESNA_metasploit_` utilisé en production,
pour ne jamais confondre une valeur de test avec un vrai flag.

## Checklist `msfconsole`

`msfconsole-checklist.md` liste, module par module, les commandes vérifiées contre cette cible avec un vrai
Metasploit (`tools/ctf-debian-xterm:latest`). Les tests ci-dessus couvrent les mêmes comportements sans Metasploit,
plus rapidement ; la checklist sert à revalider manuellement après une modification de l'émulateur ou une mise à
jour de Metasploit, ou à l'intention d'un enseignant qui veut rejouer chaque challenge avant une séance.
