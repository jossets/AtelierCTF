#!/bin/bash

VICTIM_HOST="service"
SSH_USER="vuln"
SSH_PASS="wrongpass"

# Durée totale 10 minutes
DURATION=600
END=$((SECONDS + DURATION))

echo "[*] Attaques réseau en cours pendant 10 minutes…"

# -------------------------------------------------------------------
# 1) Attaque SSH ratée en arrière-plan
# -------------------------------------------------------------------

ssh_fail_loop() {
    while [ $SECONDS -lt $END ]; do
        sshpass -p "$SSH_PASS" ssh \
            -o StrictHostKeyChecking=no \
            -o ConnectTimeout=2 \
            $SSH_USER@$VICTIM_HOST "echo test" 2>/dev/null

        echo "[SSH] Tentative échouée envoyée."
        sleep 1
    done
}

# -------------------------------------------------------------------
# 2) Scan Nmap en boucle
# -------------------------------------------------------------------

nmap_loop() {
    while [ $SECONDS -lt $END ]; do
        echo "[NMAP] Scan en cours…"
        nmap -sV -O $VICTIM_HOST >/dev/null 2>&1
        sleep 15
    done
}

# -------------------------------------------------------------------
# 3) Dirb en boucle
# -------------------------------------------------------------------

dirb_loop() {
    while [ $SECONDS -lt $END ]; do
        echo "[DIRB] Scan en cours…"
        dirb http://$VICTIM_HOST/ /usr/share/dirb/wordlists/common.txt >/dev/null 2>&1
        sleep 30
    done
}

# -------------------------------------------------------------------
# Lancement en parallèle
# -------------------------------------------------------------------

ssh_fail_loop &
nmap_loop &
dirb_loop &

wait

echo "[*] Attaques terminées."
