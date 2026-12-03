#!/usr/bin/env bash
# Prépare un hôte Ubuntu 24.04 fraîchement installé pour AtelierCTF (docs/specs.md §10).
# Idempotent : peut être relancé après une mise à jour du script.
#
#   Usage (depuis le PC de déploiement) : python deploy/deploy.py setup
#   ou à la main :                        ssh ubuntu@hôte 'sudo bash -s' < deploy/host/setup-host.sh
#
# Ne modifie PAS la configuration de sshd (pas de risque de se fermer la porte).
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "à lancer en root (sudo)"; exit 1; }
. /etc/os-release
[ "${ID}" = "ubuntu" ] || { echo "Ubuntu attendu (trouvé ${ID})"; exit 1; }

DEPLOY_USER="${DEPLOY_USER:-${SUDO_USER:-ubuntu}}"
ROOT_DIR=/opt/atelierctf
RELAY_PORTS="20000:29999"
export DEBIAN_FRONTEND=noninteractive

log() { printf '\n== %s\n' "$*"; }

log "Paquets de base"
apt-get update -q
apt-get install -y -q ca-certificates curl gnupg ufw fail2ban unattended-upgrades jq rsync

log "Docker CE (dépôt officiel)"
install -m 0755 -d /etc/apt/keyrings
if [ ! -s /etc/apt/keyrings/docker.asc ]; then
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
fi
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update -q
apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

log "Configuration du démon Docker"
# default-address-pools : l'agent crée UN réseau par étudiant ; les pools par défaut n'en permettent qu'une trentaine.
# 10.128.0.0/10 découpé en /24 = 16 384 réseaux.
# userland-proxy false : les ports publiés passent par iptables (pas un processus docker-proxy par port).
# live-restore : redémarrer dockerd (mise à jour) n'arrête pas les conteneurs.
mkdir -p /etc/docker
cat > /etc/docker/daemon.json.new <<'EOF'
{
  "default-address-pools": [{"base": "10.128.0.0/10", "size": 24}],
  "log-driver": "local",
  "log-opts": {"max-size": "10m", "max-file": "3"},
  "userland-proxy": false,
  "live-restore": true
}
EOF
if ! cmp -s /etc/docker/daemon.json.new /etc/docker/daemon.json; then
  mv /etc/docker/daemon.json.new /etc/docker/daemon.json
  systemctl restart docker
else
  rm /etc/docker/daemon.json.new
fi
systemctl enable --now docker
usermod -aG docker "${DEPLOY_USER}" || true

log "Paramètres noyau"
cat > /etc/sysctl.d/90-atelierctf.conf <<'EOF'
# Challenges ELK / Graylog (Elasticsearch)
vm.max_map_count = 262144
# Centaines de conteneurs : inotify, connexions, suivi conntrack
fs.inotify.max_user_instances = 8192
fs.inotify.max_user_watches = 1048576
net.core.somaxconn = 4096
net.netfilter.nf_conntrack_max = 524288
net.ipv4.ip_local_port_range = 32768 60999
EOF
modprobe nf_conntrack || true
sysctl --system >/dev/null

log "Pare-feu (UFW)"
# SSH autorisé AVANT l'activation. Attention : les ports publiés par Docker contournent UFW (chaîne DOCKER) ;
# seuls 80, 443 et la plage des relais TCP sont publiés par la pile (voir deploy/prod/docker-compose.yml).
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp comment 'ssh'
ufw allow 80/tcp comment 'http'
ufw allow 443/tcp comment 'https'
ufw allow "${RELAY_PORTS}/tcp" comment 'relais TCP des challenges'
ufw --force enable
ufw status verbose

log "fail2ban (sshd)"
cat > /etc/fail2ban/jail.d/atelierctf.local <<'EOF'
[sshd]
enabled = true
maxretry = 6
findtime = 10m
bantime = 1h
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban

log "Mises à jour de sécurité automatiques (sans redémarrage automatique)"
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true

log "Arborescence ${ROOT_DIR}"
install -d -m 0755 -o "${DEPLOY_USER}" -g "${DEPLOY_USER}" "${ROOT_DIR}" "${ROOT_DIR}/challs" "${ROOT_DIR}/traefik" "${ROOT_DIR}/traefik/dynamic"
install -d -m 0700 -o root -g root "${ROOT_DIR}/traefik/acme" "${ROOT_DIR}/backups"
[ -f "${ROOT_DIR}/traefik/acme/acme.json" ] || install -m 0600 /dev/null "${ROOT_DIR}/traefik/acme/acme.json"

log "Sauvegarde quotidienne de la base (14 jours)"
cat > /usr/local/sbin/atelier-backup <<'EOF'
#!/bin/sh
# Dump PostgreSQL de la plateforme, compressé, conservé 14 jours.
set -eu
dir=/opt/atelierctf/backups
cid=$(docker ps -q --filter label=com.docker.compose.project=atelier --filter label=com.docker.compose.service=db)
[ -n "$cid" ] || { echo "base atelier non démarrée"; exit 0; }
f="$dir/atelier-$(date +%Y%m%d-%H%M).sql.gz"
docker exec "$cid" pg_dump -U atelier -d atelier | gzip > "$f.tmp" && mv "$f.tmp" "$f"
chmod 600 "$f"
find "$dir" -name 'atelier-*.sql.gz' -mtime +14 -delete
EOF
chmod 0750 /usr/local/sbin/atelier-backup
echo '17 3 * * * root /usr/local/sbin/atelier-backup >/var/log/atelier-backup.log 2>&1' > /etc/cron.d/atelier-backup

log "Terminé"
docker version --format 'Docker {{.Server.Version}}'
docker compose version
