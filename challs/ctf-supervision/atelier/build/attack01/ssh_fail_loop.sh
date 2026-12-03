#!/bin/bash

HOST="service"
PORT="22"
USER="vuln"
FAKE_PASSWORD="wrongpass"

DURATION=600
END=$((SECONDS + DURATION))

echo "[*] Envoi de tentatives SSH ratées vers $HOST pendant 10 minutes..."

while [ $SECONDS -lt $END ]; do
    sshpass -p "$FAKE_PASSWORD" ssh \
        -o StrictHostKeyChecking=no \
        -o ConnectTimeout=2 \
        -p $PORT $USER@$HOST "echo test" 2>/dev/null

    echo "[*] Tentative envoyée..."
    sleep 1
done

echo "[*] Attaque terminée."
