"""Pilotage de Docker : réseaux par étudiant, conteneurs, ports publiés, labels Traefik, nettoyage (docs/specs.md §6).

Invariants de sécurité, appliqués quoi que demande l'appelant :
- jamais de conteneur privilégié, de volume, de périphérique, ni de réseau/PID/IPC de l'hôte ;
- seulement des images autorisées (motifs) et déjà présentes sur l'hôte : aucun téléchargement ;
- mémoire, CPU, nombre de processus et journaux bornés ;
- chaque étudiant a son propre réseau bridge ; ``isolated`` = réseau interne, sans sortie ni accès à l'hôte.

Les capacités Linux par défaut de Docker sont conservées, sans ``no-new-privileges`` : les challenges d'élévation de
privilèges reposent sur des binaires setuid à l'intérieur du conteneur. Un service peut en revanche **demander** à être
durci (``read_only``, ``tmpfs``, ``no_new_privileges``, voir ``ServiceSpec``).
"""
from __future__ import annotations

import fnmatch
import logging
import os
import random
import re
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone

import docker
from docker.errors import APIError, ImageNotFound, NotFound
from docker.types import LogConfig

from .config import AgentSettings
from .schemas import InstanceCreate, InstanceInfo, ReconcileResult, ServiceInfo, ServiceSpec
from .state import ExpiryStore

log = logging.getLogger("atelier.agent")

L = "atelier."  # espace de noms des labels (docs/specs.md §6.1)


class AgentError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def _epoch(dt: float) -> datetime:
    return datetime.fromtimestamp(dt, tz=timezone.utc)


def _memory_mb(value: str) -> float:
    m = re.fullmatch(r"(\d+)([kmg]?)", value)
    if not m:
        raise AgentError(422, f"mémoire invalide : {value}")
    n, unit = int(m.group(1)), m.group(2)
    return {"": n / 1024 / 1024, "k": n / 1024, "m": n, "g": n * 1024}[unit]


class Orchestrator:
    def __init__(self, settings: AgentSettings, client: docker.DockerClient | None = None,
                 store: ExpiryStore | None = None) -> None:
        self.s = settings
        self.client = client or docker.from_env(timeout=120)
        self.store = store if store is not None else ExpiryStore(settings.state_file)
        self._user_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
        self._guard = threading.Lock()
        self._edge_lock = threading.Lock()
        self._create_slots = threading.BoundedSemaphore(settings.create_concurrency)
        self._traefik_id: str | None = None

    # ------------------------------------------------------------------ utilitaires

    def _user_lock(self, user: int) -> threading.Lock:
        with self._guard:
            return self._user_locks[user]

    def network_name(self, user: int) -> str:
        return f"{self.s.scope}-u{user}"

    def _list(self, label_filters: list[str], all: bool = True) -> list:
        """Comme ``containers.list``, sans échouer si un conteneur disparaît entre la liste et son inspection.

        Le SDK liste puis inspecte chaque conteneur : un arrêt concurrent (autre étudiant, autre verrou) le fait
        disparaître entre les deux, et ``containers.list`` lève alors NotFound pour toute la liste.
        """
        out = []
        for row in self.client.api.containers(all=all, filters={"label": label_filters}):
            try:
                out.append(self.client.containers.get(row["Id"]))
            except NotFound:
                pass
        return out

    def _containers(self, **labels: str) -> list:
        return self._list([f"{L}scope={self.s.scope}"] + [f"{L}{k}={v}" for k, v in labels.items()])

    def _by_instance(self, containers: list) -> dict[str, list]:
        out: dict[str, list] = defaultdict(list)
        for c in containers:
            iid = c.labels.get(f"{L}instance")
            if iid:
                out[iid].append(c)
        return out

    def _expires(self, iid: str, containers: list) -> float:
        stored = self.store.get(iid)
        if stored is not None:
            return stored
        try:
            return float(containers[0].labels.get(f"{L}expires", "0"))
        except ValueError:
            return 0.0

    def _traefik(self):
        if not self.s.traefik_container:
            return None
        try:
            c = self.client.containers.get(self.s.traefik_container)
        except NotFound:
            log.warning("conteneur Traefik introuvable : %s", self.s.traefik_container)
            return None
        self._traefik_id = c.id
        return c

    def check_image(self, image: str) -> None:
        name = image if ":" in image.rsplit("/", 1)[-1] else f"{image}:latest"
        if not any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(image, p) for p in self.s.image_patterns):
            raise AgentError(403, f"image non autorisée sur cet hôte : {image}")
        try:
            self.client.images.get(image)
        except ImageNotFound:
            raise AgentError(422, f"image absente de l'hôte : {image} (à transférer avec tools/push_images)") from None

    # ------------------------------------------------------------------ réseaux

    def _ensure_network(self, user: int, policy: str, with_traefik: bool):
        """Réseau bridge de l'étudiant. À appeler sous le verrou de l'étudiant."""
        name = self.network_name(user)
        nets = self.client.networks.list(names=[name])
        net = next((n for n in nets if n.name == name), None)
        if net is not None and net.attrs.get("Labels", {}).get(f"{L}policy") != policy:
            if self._attached(net):
                raise AgentError(409, "des instances tournent déjà avec une autre politique réseau : "
                                      "les arrêter d'abord")
            self._remove_network(net)
            net = None
        if net is None:
            try:
                net = self.client.networks.create(
                    name, driver="bridge", internal=(policy == "isolated"),
                    labels={f"{L}scope": self.s.scope, f"{L}user": str(user), f"{L}policy": policy},
                    options={"com.docker.network.bridge.enable_icc": "true"},
                )
            except APIError as exc:
                if "address pools" in str(exc):
                    raise AgentError(503, "plus de sous-réseau libre pour un nouvel étudiant : régler "
                                          "default-address-pools du démon Docker (deploy/host/setup-host.sh)") from None
                raise
        if with_traefik and (traefik := self._traefik()) is not None:
            net.reload()
            if traefik.id not in (net.attrs.get("Containers") or {}):
                try:
                    net.connect(traefik)
                except APIError as exc:
                    if "already exists" not in str(exc):
                        raise
        return net

    def _attached(self, net) -> list[str]:
        """Conteneurs reliés au réseau, sauf Traefik."""
        if self.s.traefik_container and self._traefik_id is None:
            self._traefik()
        net.reload()
        return [cid for cid in (net.attrs.get("Containers") or {}) if cid != self._traefik_id]

    def _remove_network(self, net) -> None:
        net.reload()
        for cid in list(net.attrs.get("Containers") or {}):
            try:
                net.disconnect(cid, force=True)
            except (APIError, NotFound):
                pass
        try:
            net.remove()
        except NotFound:
            pass

    def _drop_network_if_empty(self, user: int) -> None:
        name = self.network_name(user)
        for net in self.client.networks.list(names=[name]):
            if net.name == name and not self._attached(net):
                self._remove_network(net)

    # ------------------------------------------------------------------ création

    def create(self, req: InstanceCreate) -> InstanceInfo:
        iid = str(req.instance_id)
        existing = self._containers(instance=iid)
        if existing:  # idempotent : le serveur web peut renvoyer la même demande après un délai d'attente
            return self._info(iid, existing)
        if req.ttl > self.s.max_ttl:
            raise AgentError(422, f"durée de vie maximale : {self.s.max_ttl} s")
        for svc in req.services.values():
            self.check_image(svc.image)
        if len(self._by_instance(self._containers())) >= self.s.max_instances:
            raise AgentError(503, "hôte plein : nombre maximal d'instances atteint")

        acquired = self._create_slots.acquire(timeout=120)
        if not acquired:
            raise AgentError(503, "hôte occupé, réessayer")
        try:
            with self._user_lock(req.user):
                return self._create_locked(req, iid)
        finally:
            self._create_slots.release()

    def _create_locked(self, req: InstanceCreate, iid: str) -> InstanceInfo:
        existing = self._containers(instance=iid)  # deux demandes simultanées pour la même instance
        if existing:
            return self._info(iid, existing)
        now = time.time()
        expires = now + req.ttl
        has_http = any(s.http for s in req.services.values())
        net = self._ensure_network(req.user, req.network_policy, with_traefik=has_http)
        created = []
        try:
            used = self._used_ports()
            for name, svc in req.services.items():
                self._run_service(req, iid, name, svc, net.name, now, expires, used, created)
        except Exception:
            for c in created:
                try:
                    c.remove(force=True)
                except (APIError, NotFound):
                    pass
            self._drop_network_if_empty(req.user)
            raise
        self.store.set(iid, expires)
        log.info("instance %s créée (user %s, box %s)", iid, req.user, req.box)
        return self._info(iid, created)

    def _host_alias(self, box: str, service: str) -> str:
        return box if service == "main" else f"{box}-{service}"[:63]

    def _url(self, iid: str, service: str, route: str) -> str:
        port = f":{self.s.public_port}" if self.s.public_port else ""
        if route == "fqdn":
            return f"{self.s.url_scheme}://{iid}-{service}.{self.s.public_host}{port}/"
        return f"{self.s.url_scheme}://{self.s.public_host}{port}/i/{iid}/{service}/"

    def traefik_config(self) -> dict:
        """Configuration dynamique Traefik (provider HTTP) : un routeur par service web en marche.

        Traefik interroge cette route au lieu de lire le socket Docker : l'agent reste le seul à y avoir accès.
        Le serveur est désigné par le nom du conteneur, résolu par le DNS Docker sur le réseau de l'étudiant,
        auquel l'agent a relié Traefik.
        """
        extra = [m.strip() for m in self.s.traefik_middlewares.split(",") if m.strip()]
        routers: dict = {}
        services: dict = {}
        middlewares: dict = {}
        for c in self._list([f"{L}scope={self.s.scope}", f"{L}http_port"], all=False):
            lb = c.labels
            iid, svc, port = lb.get(f"{L}instance"), lb.get(f"{L}service"), lb.get(f"{L}http_port")
            if not (iid and svc and port and port.isdigit()):
                continue
            name = f"{self.s.scope}-{iid}-{svc}"
            if lb.get(f"{L}route") == "fqdn":
                rule, mws = f"Host(`{iid}-{svc}.{self.s.public_host}`)", []
            else:
                rule, mws = f"PathPrefix(`/i/{iid}/{svc}/`)", [f"{name}-strip"]
                middlewares[f"{name}-strip"] = {"stripPrefix": {"prefixes": [f"/i/{iid}/{svc}"]}}
            router = {"rule": rule, "service": name, "entryPoints": [self.s.traefik_entrypoint],
                      "middlewares": extra + mws}  # contrôle d'accès d'abord, puis réécriture du chemin
            if self.s.traefik_tls:
                router["tls"] = {}
            routers[name] = router
            services[name] = {"loadBalancer": {"servers": [{"url": f"http://{c.name}:{port}"}]}}
        http: dict = {}
        if routers:
            http = {"routers": routers, "services": services}
            if middlewares:
                http["middlewares"] = middlewares
        return {"http": http} if http else {}

    def _resources(self, svc: ServiceSpec) -> dict:
        mem = svc.resources.memory or self.s.default_memory
        if _memory_mb(mem) > self.s.max_memory_mb:
            mem = f"{self.s.max_memory_mb}m"
        cpus = min(svc.resources.cpus or self.s.default_cpus, self.s.max_cpus)
        pids = min(svc.resources.pids or self.s.default_pids, self.s.max_pids)
        return {"mem_limit": mem, "memswap_limit": mem, "nano_cpus": int(cpus * 1e9), "pids_limit": pids}

    def _hardening(self, svc: ServiceSpec, mem_limit: str) -> dict:
        """Options demandées par le service : racine en lecture seule, tmpfs, ``no-new-privileges``.

        Un tmpfs est toujours ``nosuid,nodev`` (et ``noexec`` sauf demande) ; sa taille est ramenée à la limite mémoire
        du conteneur, qui la borne de toute façon (pages comptées dans son cgroup).
        """
        out: dict = {}
        if svc.read_only:
            out["read_only"] = True
        if svc.no_new_privileges:
            out["security_opt"] = ["no-new-privileges"]
        if svc.tmpfs:
            cap = _memory_mb(mem_limit)
            mounts = {}
            for t in svc.tmpfs:
                size = t.size if _memory_mb(t.size) <= cap else mem_limit
                opts = ["rw", "nosuid", "nodev", "exec" if t.exec else "noexec", f"size={size}"]
                opts += [f"mode={t.mode}"] if t.mode else []
                opts += [f"uid={t.uid}"] if t.uid is not None else []
                opts += [f"gid={t.gid}"] if t.gid is not None else []
                mounts[t.path] = ",".join(opts)
            out["tmpfs"] = mounts
        return out

    def _used_ports(self) -> set[int]:
        used: set[int] = set()
        for c in self._containers():
            for bindings in (c.attrs.get("HostConfig", {}).get("PortBindings") or {}).values():
                for b in bindings or []:
                    if str(b.get("HostPort", "")).isdigit():
                        used.add(int(b["HostPort"]))
        return used

    def _pick_port(self, used: set[int]) -> int:
        for _ in range(1000):
            port = random.randint(self.s.port_min, self.s.port_max)  # aléatoire : pas de balayage prévisible
            if port not in used:
                used.add(port)
                return port
        raise AgentError(503, "plus de port libre dans la plage")

    def _base_labels(self, req: InstanceCreate, iid: str, name: str, now: float, expires: float) -> dict[str, str]:
        return {
            f"{L}scope": self.s.scope, f"{L}instance": iid, f"{L}user": str(req.user), f"{L}box": req.box,
            f"{L}service": name, f"{L}kind": req.kind, f"{L}policy": req.network_policy,
            f"{L}created": str(int(now)), f"{L}expires": str(int(expires)),
        }

    def _start_with_ports(self, create, published: list[int], used: set[int], what: str):
        """Crée puis démarre un conteneur ; un port tiré au hasard peut être pris entre-temps : on réessaie."""
        last_error: Exception | None = None
        for _ in range(10):
            container = create({p: self._pick_port(used) for p in published})
            try:
                container.start()
                container.reload()
                return container
            except APIError as exc:
                container.remove(force=True)
                msg = str(exc).lower()
                if published and ("port is already allocated" in msg or "address already in use" in msg):
                    last_error = exc
                    continue
                raise AgentError(500, f"démarrage impossible ({what}) : {exc.explanation or exc}") from None
        raise AgentError(503, f"pas de port libre après 10 essais : {last_error}")

    def _run_service(self, req: InstanceCreate, iid: str, name: str, svc: ServiceSpec, network: str,
                     now: float, expires: float, used: set[int], created: list) -> None:
        """Démarre le service (et ses relais) ; chaque conteneur est ajouté à ``created`` dès sa création."""
        host = self._host_alias(req.box, name)
        aliases = [host] + ([f"{req.box}-main"] if name == "main" else [name])
        env = dict(svc.env)
        if req.flag is not None:
            env["FLAG"] = req.flag
        labels = self._base_labels(req, iid, name, now, expires) | {f"{L}host": host}
        if svc.http:
            # En mode fqdn, chaque instance a sa propre origine : on ne revient jamais au mode path partagé.
            route = "fqdn" if self.s.route_mode == "fqdn" else (svc.http.route or "path")
            labels[f"{L}url"] = self._url(iid, name, route)
            labels[f"{L}route"] = route
            labels[f"{L}http_port"] = str(svc.http.port)
        resources = self._resources(svc)
        hardening = self._hardening(svc, resources["mem_limit"])
        published = [t.port for t in svc.tcp if t.publish]
        # Docker ne publie aucun port sur un réseau internal : en « isolated », un relais s'en charge.
        direct = published if req.network_policy == "internet" else []

        def create(ports: dict[int, int]):
            return self.client.containers.create(
                svc.image,
                name=f"{self.s.scope}-{iid}-{name}",
                hostname=host,
                environment=env,
                labels=labels,
                network=network,
                networking_config={network: self.client.api.create_endpoint_config(aliases=aliases)},
                ports={f"{p}/tcp": (self.s.publish_ip, hp) for p, hp in ports.items()} or None,
                privileged=False,
                cap_add=None,
                devices=None,
                volumes=None,
                restart_policy={"Name": "no"},
                log_config=LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),
                **resources,
                **hardening,
            )

        created.append(self._start_with_ports(create, direct, used, name))
        if not direct:
            for port in published:
                created.append(self._run_relay(req, iid, name, host, port, network, now, expires, used))

    def _edge_network(self):
        name = f"{self.s.scope}-edge"
        with self._edge_lock:  # partagé par tous les étudiants : deux premiers relais simultanés n'en créent qu'un
            for net in self.client.networks.list(names=[name]):
                if net.name == name:
                    return net
            return self.client.networks.create(
                name, driver="bridge", labels={f"{L}scope": self.s.scope, f"{L}role": "edge"},
                options={"com.docker.network.bridge.enable_icc": "false"})  # les relais ne se voient pas entre eux

    def _run_relay(self, req: InstanceCreate, iid: str, service: str, target: str, port: int, network: str,
                   now: float, expires: float, used: set[int]):
        if not self.s.relay_image:
            raise AgentError(422, "port publié en mode isolated : ATELIER_AGENT_RELAY_IMAGE n'est pas configuré")
        edge = self._edge_network()
        labels = self._base_labels(req, iid, f"{service}-relay-{port}", now, expires) | {
            f"{L}role": "relay", f"{L}relay_for": service, f"{L}relay_port": str(port)}

        def create(ports: dict[int, int]):
            c = self.client.containers.create(
                self.s.relay_image,
                command=["python", "-m", "atelier_agent.relay", target, str(port), "10000"],
                entrypoint=[],
                name=f"{self.s.scope}-{iid}-{service}-relay-{port}",
                labels=labels,
                network=edge.name,
                ports={"10000/tcp": (self.s.publish_ip, ports[port])},
                user="65534:65534",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                restart_policy={"Name": "no"},
                mem_limit="64m", nano_cpus=int(0.25e9), pids_limit=32,
                log_config=LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),
            )
            try:
                self.client.networks.get(network).connect(c)
            except Exception:
                c.remove(force=True)
                raise
            return c

        return self._start_with_ports(create, [port], used, f"relais {service}:{port}")

    # ------------------------------------------------------------------ lecture

    def _info(self, iid: str, containers: list) -> InstanceInfo:
        services: dict[str, ServiceInfo] = {}
        relays: dict[str, dict[str, str]] = defaultdict(dict)
        states = []
        alive = []
        for c in containers:
            try:
                c.reload()
            except NotFound:  # supprimé entre-temps (arrêt concurrent)
                continue
            alive.append(c)
        if not alive:
            raise AgentError(404, "instance inconnue")
        containers = alive
        for c in containers:
            lb = c.labels
            states.append(c.status)
            tcp: dict[str, str] = {}
            for key, bindings in (c.attrs.get("NetworkSettings", {}).get("Ports") or {}).items():
                for b in bindings or []:
                    if b.get("HostPort"):
                        tcp[key.split("/")[0]] = f"{self.s.public_host}:{b['HostPort']}"
                        break
            if lb.get(f"{L}role") == "relay":
                if "10000" in tcp:
                    relays[lb.get(f"{L}relay_for", "")][lb.get(f"{L}relay_port", "")] = tcp["10000"]
                continue
            services[lb.get(f"{L}service", c.name)] = ServiceInfo(
                container=c.name, state=c.status, host=lb.get(f"{L}host", ""), url=lb.get(f"{L}url"), tcp=tcp)
        for svc, mapping in relays.items():
            if svc in services:
                services[svc].tcp.update(mapping)
        if all(s == "running" for s in states):
            state = "running"
        elif any(s in ("exited", "dead", "removing") for s in states):
            state = "failed"
        else:
            state = "starting"
        first = next((c.labels for c in containers if c.labels.get(f"{L}role") != "relay"), containers[0].labels)
        return InstanceInfo(
            id=iid, user=int(first.get(f"{L}user", "0")), box=first.get(f"{L}box", ""),
            kind=first.get(f"{L}kind", "box"), network_policy=first.get(f"{L}policy", "isolated"), state=state,
            created_at=_epoch(float(first.get(f"{L}created", "0"))),
            expires_at=_epoch(self._expires(iid, containers)), services=services,
        )

    def get(self, iid: str) -> InstanceInfo:
        containers = self._containers(instance=iid)
        if not containers:
            raise AgentError(404, "instance inconnue")
        return self._info(iid, containers)

    def list(self, user: int | None = None) -> list[InstanceInfo]:
        filt = {"user": str(user)} if user is not None else {}
        infos = []
        for iid, cs in self._by_instance(self._containers(**filt)).items():
            try:
                infos.append(self._info(iid, cs))
            except AgentError:  # instance arrêtée pendant la lecture
                pass
        return sorted(infos, key=lambda i: i.created_at)

    # ------------------------------------------------------------------ modifications

    def extend(self, iid: str, ttl: int) -> InstanceInfo:
        containers = self._containers(instance=iid)
        if not containers:
            raise AgentError(404, "instance inconnue")
        if ttl > self.s.max_ttl:
            raise AgentError(422, f"durée de vie maximale : {self.s.max_ttl} s")
        self.store.set(iid, time.time() + ttl)
        return self._info(iid, containers)

    def delete(self, iid: str) -> None:
        containers = self._containers(instance=iid)
        if not containers:
            self.store.drop(iid)
            raise AgentError(404, "instance inconnue")
        user = int(containers[0].labels.get(f"{L}user", "0"))
        with self._user_lock(user):
            self._remove_containers(containers)
            self.store.drop(iid)
            self._drop_network_if_empty(user)
        log.info("instance %s arrêtée", iid)

    def _remove_containers(self, containers: list) -> None:
        for c in containers:
            try:
                c.remove(force=True)
            except NotFound:
                pass

    # ------------------------------------------------------------------ nettoyage et réconciliation

    def cleanup(self) -> dict:
        """Arrête les instances expirées, supprime les réseaux vides et les conteneurs sans instance."""
        now = time.time()
        removed = []
        containers = self._containers()
        for c in containers:
            if not c.labels.get(f"{L}instance"):
                self._remove_containers([c])
        groups = self._by_instance(containers)
        for iid, cs in groups.items():
            if self._expires(iid, cs) <= now:
                user = int(cs[0].labels.get(f"{L}user", "0"))
                with self._user_lock(user):
                    self._remove_containers(cs)
                    self.store.drop(iid)
                removed.append(iid)
        self.store.keep_only(set(groups) - set(removed))
        self._traefik()
        networks = 0
        for net in self.client.networks.list(filters={"label": [f"{L}scope={self.s.scope}"]}):
            try:
                user = int(net.attrs.get("Labels", {}).get(f"{L}user", "0"))
            except ValueError:
                continue
            with self._user_lock(user):
                try:
                    if not self._attached(net):
                        self._remove_network(net)
                        networks += 1
                except NotFound:  # supprimé par un arrêt d'instance entre la liste et la prise du verrou
                    pass
        if removed or networks:
            log.info("nettoyage : %d instance(s) expirée(s), %d réseau(x) supprimé(s)", len(removed), networks)
        return {"expired": removed, "networks_removed": networks}

    def reconcile(self, expected: dict[str, float]) -> ReconcileResult:
        """La base du serveur web fait foi : ce qu'elle ne connaît pas est arrêté, les expirations sont alignées."""
        groups = self._by_instance(self._containers())
        removed, updated = [], 0
        for iid, cs in groups.items():
            if iid not in expected:
                user = int(cs[0].labels.get(f"{L}user", "0"))
                with self._user_lock(user):
                    self._remove_containers(cs)
                    self.store.drop(iid)
                    self._drop_network_if_empty(user)
                removed.append(iid)
            elif self.store.get(iid) != expected[iid]:
                self.store.set(iid, expected[iid])
                updated += 1
        missing = sorted(set(expected) - set(groups))
        return ReconcileResult(removed=sorted(removed), missing=missing, updated=updated)

    # ------------------------------------------------------------------ inventaire

    def images(self) -> list[dict]:
        out = []
        for img in self.client.images.list():
            tags = [t for t in img.tags if any(fnmatch.fnmatchcase(t, p) for p in self.s.image_patterns)]
            if tags:
                out.append({"tags": sorted(tags), "id": img.id, "created": img.attrs.get("Created"),
                            "size": img.attrs.get("Size")})
        return sorted(out, key=lambda i: i["tags"][0])

    def health(self) -> dict:
        info = self.client.info()
        groups = self._by_instance(self._containers())
        load = os.getloadavg() if hasattr(os, "getloadavg") else None
        return {
            "status": "ok",
            "instances": len(groups),
            "max_instances": self.s.max_instances,
            "cpus": info.get("NCPU"),
            "memory_total": info.get("MemTotal"),
            "load": list(load) if load else None,
            "containers_running": info.get("ContainersRunning"),
            "docker_version": info.get("ServerVersion"),
        }
