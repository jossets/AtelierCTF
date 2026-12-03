# Déploiement en production

Un seul hôte Ubuntu 24.04 porte toute la plateforme : Traefik, le web, PostgreSQL, l'agent et les challenges
(docs/specs.md §10). Tout se pilote **depuis le PC de développement**, par SSH : les images sont construites en local
puis envoyées sur l'hôte (aucun registre).

| Fichier | Versionné | Rôle |
|---|---|---|
| `deploy.py` | oui | Outil de déploiement (voir `python deploy/deploy.py -h`). |
| `sites/yoloctf.yml` | oui | Le site : IP, nom de la plateforme, domaine des labs. Aucun secret. |
| `host/setup-host.sh` | oui | Préparation d'un hôte vierge : Docker, pare-feu, sysctl, fail2ban, sauvegardes. |
| `prod/docker-compose.yml` | oui | La pile de production, copiée dans `/opt/atelierctf/`. |
| `prod/traefik/dynamic/atelier.yml.tmpl` | oui | Routes fixes de Traefik (plateforme, apex, ticket, ForwardAuth). |
| `servers.yml` | **non** | Accès SSH : utilisateur et clé. |
| `creds/` | **non** | Clé SSH, `known_hosts`, `ovh.env`. |

Sur l'hôte, `/opt/atelierctf/.env` (root, 600) contient les secrets. Ils sont **générés sur l'hôte**, ne transitent
jamais en clair dans une ligne de commande et ne sont jamais affichés.

## Première installation

```sh
python deploy/deploy.py setup                  # Docker CE, UFW (22, 80, 443, 20000-29999), sysctl, fail2ban, cron
python deploy/deploy.py env --acme staging     # .env : mot de passe de la base, clé secrète, jeton de l'agent
python deploy/deploy.py images                 # construit et envoie toutes les images (long la première fois)
python deploy/deploy.py up                     # configuration + challs/ + docker compose up -d
python deploy/deploy.py create-teacher --email prof@exemple.org --name "Prénom Nom"
```

Le lien d'activation affiché est valable 14 jours et ne sert qu'une fois.

## Certificat wildcard (Let's Encrypt, DNS-01 OVH)

Chaque instance a son propre nom d'hôte (`<instance>-<service>.yoloctf.org`). Il faut donc un certificat
`*.yoloctf.org`, qui ne s'obtient que par un défi DNS. Traefik crée un enregistrement TXT dans la zone par l'API OVH.

1. Créer les clés sur <https://eu.api.ovh.com/createToken/> en restreignant les droits à la zone :

   | Méthode | Chemin |
   |---|---|
   | GET | `/domain/zone/yoloctf.org/*` |
   | POST | `/domain/zone/yoloctf.org/*` |
   | DELETE | `/domain/zone/yoloctf.org/*` |

   Durée : illimitée (le certificat est renouvelé tous les 60 jours environ). Restriction IP possible : `37.187.26.64`.

2. Les recopier dans `deploy/creds/ovh.env`, un fichier non versionné :

   ```sh
   OVH_ENDPOINT=ovh-eu
   OVH_APPLICATION_KEY=...
   OVH_APPLICATION_SECRET=...
   OVH_CONSUMER_KEY=...
   ```

3. Faire un essai sur l'autorité de test (pas de quota), puis passer en production :

   ```sh
   python deploy/deploy.py env --ovh --acme staging && python deploy/deploy.py up
   python deploy/deploy.py logs traefik            # attendre « certificate obtained » (1 à 3 min)
   python deploy/deploy.py env --ovh --acme prod && python deploy/deploy.py up
   ```

   Changer d'autorité vide `acme.json`. Tant qu'il n'y a pas de certificat, Traefik présente un certificat
   auto-signé : le site répond, mais les navigateurs affichent une alerte.

## Mises à jour

```sh
python deploy/deploy.py images && python deploy/deploy.py up   # nouvelle version de la plateforme ou des boxes
python deploy/deploy.py sync                                   # challs/ seulement (textes, flags, pièces jointes)
python deploy/deploy.py status
python deploy/deploy.py logs web --tail 200
```


Les enseignants peuvent modifier textes et YAML dans l'interface (`/teacher/challs`). `up` et `sync` remplacent `challs/` :
ils **refusent** de le faire tant que des modifications de l'éditeur n'ont pas été récupérées. Procédure : télécharger le
patch, l'appliquer au dépôt (`git apply`), committer, puis « Tout annuler » dans l'interface, et seulement ensuite
`up`/`sync` (ou `--force` pour les écraser).

`images` n'envoie que les images absentes de l'hôte : l'identifiant local est comparé à celui de l'hôte. Les images
de la plateforme sont étiquetées par leur identifiant, donc jamais `latest`. Le tag est enregistré dans le `.env` de
l'hôte, et `up` l'applique.

Les migrations de base sont jouées au démarrage du conteneur web. Après une mise à jour, les instances en cours
continuent de tourner : l'agent recharge son état et réconcilie au démarrage.

## Points d'attention

- **Ports publiés par Docker** : ils contournent UFW. La pile ne publie que 80, 443 et la plage des relais TCP
  (20000-29999). Web, base et agent ne sont joignables que par les réseaux Docker internes.
- **Réseaux** : `daemon.json` réserve `10.128.0.0/10` découpé en /24, soit 16 384 réseaux. L'agent crée un réseau par
  étudiant ; sans ce réglage, Docker s'arrête vers une trentaine de réseaux.
- **Sauvegardes** : `pg_dump` quotidien à 3 h 17 dans `/opt/atelierctf/backups`, conservé 14 jours. Penser à copier
  ces fichiers hors de l'hôte.
- **SSH** : le script ne touche pas à sshd ; fail2ban bannit 1 h après 6 échecs en 10 min.
- **Connexion par IP** : `sites/yoloctf.yml` donne l'adresse. L'ancien serveur peut encore répondre au nom
  pendant la propagation DNS. La clé d'hôte est épinglée dans `creds/known_hosts`.
- Si l'hôte est réinstallé, retirer son ancienne entrée de `creds/known_hosts`.
