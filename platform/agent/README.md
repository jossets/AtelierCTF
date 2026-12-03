# platform/agent

Agent de challenges : **un par hôte**, seul composant qui accède au socket Docker. Il remplace
`tools/challenge-box-provider`. Spécification : [docs/specs.md §6](../../docs/specs.md).

Il ne lit pas `challs/` : le serveur web lui envoie la description complète de l'instance (images, ports, variables,
flag). La base du serveur web fait foi ; l'agent ne garde que les expirations (fichier d'état + labels).

## API (jeton `Authorization: Bearer`)

| Méthode | Rôle |
|---|---|
| `POST /instances` | Crée l'instance (idempotent sur `instance_id`). Corps : voir `atelier_agent/schemas.py` (`InstanceCreate`). |
| `GET /instances?user=` · `GET /instances/{id}` | État, nom DNS de chaque service, URL web, `hôte:port` publiés, expiration. |
| `POST /instances/{id}/extend` | `{"ttl": secondes}` : nouvelle expiration = maintenant + ttl (borné par `MAX_TTL`). |
| `DELETE /instances/{id}` | Arrête l'instance, supprime le réseau de l'étudiant s'il est vide. |
| `POST /reconcile` | `{"instances": [{"id", "expires_at"}]}` : arrête ce que la base ne connaît pas, aligne les expirations. |
| `POST /cleanup` | Lance tout de suite le nettoyage (sinon toutes les 30 s). |
| `GET /traefik/config` | Configuration dynamique pour le provider HTTP de Traefik (un routeur par service web). |
| `GET /images` | Images autorisées présentes sur l'hôte (tags, id). |
| `GET /health` | Charge, nombre d'instances, version de Docker. |

Exemple de création :

```json
{"instance_id": "…uuid…", "user": 12, "box": "ctf-demo-nginx", "kind": "box", "network_policy": "isolated",
 "ttl": 3600, "flag": null,
 "services": {"main": {"image": "ctf-demo-nginx", "http": {"port": 80}, "tcp": [{"port": 22, "publish": true}],
                       "env": {}, "resources": {"memory": "256m", "cpus": 0.5, "pids": 200}}}}
```

## Ce que l'agent garantit, quoi que demande l'appelant

- Images : seulement celles qui correspondent à `ATELIER_AGENT_IMAGE_PATTERNS` et **déjà présentes** sur l'hôte
  (jamais de téléchargement ; transfert par `tools/push_images`).
- Conteneurs : ni privilégiés, ni volumes, ni périphériques, ni réseau/PID de l'hôte ; mémoire, CPU, processus et journaux
  bornés. Les capacités par défaut de Docker sont gardées (challenges d'élévation de privilèges avec setuid).
- Durcissement **à la demande du service** (jamais imposé, rien par défaut) : `read_only: true` (racine en lecture
  seule), `no_new_privileges: true`, `tmpfs: [{path, size, mode, uid, gid, exec}]` (≤ 16). Chaque tmpfs est toujours
  `nosuid,nodev`, `noexec` sauf `exec: true`, taille 64m par défaut ramenée à la limite mémoire du conteneur ; chemins
  absolus normalisés, jamais sous `/proc`, `/sys`, `/dev` ; `mode` octal sans bit setuid/setgid.
- Réseau : un bridge par étudiant (`atelier-u<id>`). `isolated` = réseau `internal` : pas de route vers Internet ni vers
  l'hôte. `internet` = sortie autorisée. Aucune communication entre étudiants.
- Ports publiés (`tcp.publish`) : port aléatoire dans `PORT_MIN`–`PORT_MAX`, fermé à l'expiration.
  Docker ne publie rien pour un réseau `internal` : en `isolated`, un **relais TCP** (cette même image, utilisateur
  nobody, lecture seule, aucune capacité) est relié au réseau de l'étudiant et au réseau `atelier-edge` et porte le port
  publié. Il ne sait joindre que son service. En `internet`, le port est publié directement.
- Web : Traefik lit `GET /traefik/config` (provider HTTP ; il n'a pas accès au socket Docker). `ROUTE_MODE=fqdn`
  (défaut) : `<instance>-<service>.<PUBLIC_HOST>` pour tous les services, une origine par instance. `ROUTE_MODE=path` :
  repli sans DNS wildcard, `/i/<instance>/<service>/` (préfixe retiré) sauf pour les services en `route: fqdn` ; toutes
  les instances partagent alors une origine (voir docs/specs.md §6.3). Les middlewares de `TRAEFIK_MIDDLEWARES`
  (ForwardAuth, en-têtes) passent en premier. Le conteneur Traefik (`TRAEFIK_CONTAINER`) est relié au réseau de
  chaque étudiant qui a une instance web et joint le service par le nom du conteneur.
- Noms DNS sur le réseau de l'étudiant : `<box>` pour le service `main`, `<box>-<service>` pour les autres (plus le nom
  du service seul, pour les échanges internes à une box).

## Configuration (`ATELIER_AGENT_*`)

`TOKEN` (obligatoire, ≥ 32 caractères), `PUBLIC_HOST`, `PUBLIC_PORT`, `URL_SCHEME`, `ROUTE_MODE`, `TRAEFIK_CONTAINER`,
`TRAEFIK_ENTRYPOINT`, `TRAEFIK_MIDDLEWARES`, `TRAEFIK_TLS`, `IMAGE_PATTERNS`, `RELAY_IMAGE`, `PUBLISH_IP`,
`PORT_MIN`/`PORT_MAX`, `MAX_INSTANCES`, `MAX_TTL`, `DEFAULT_MEMORY`/`MAX_MEMORY_MB`, `DEFAULT_CPUS`/`MAX_CPUS`,
`DEFAULT_PIDS`/`MAX_PIDS`, `CREATE_CONCURRENCY`, `STATE_FILE`, `CLEANUP_INTERVAL`, `SCOPE`. Voir `atelier_agent/config.py`.

## Lancer

```bash
cd platform/compose
docker compose -f docker-compose.agent.yml up -d --build     # ATELIER_AGENT_TOKEN dans .env
```

## Tests

```bash
cd platform/agent
python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"
docker build -t atelier/agent:dev .          # image du relais, utilisée par les tests
.venv/Scripts/python -m pytest
```

Les tests d'intégration utilisent le Docker local (`traefik/whoami:v1.11` comme challenge), avec le préfixe
`ateliertest`, et ne touchent pas aux instances réelles. Sans Docker, ils sont ignorés.
