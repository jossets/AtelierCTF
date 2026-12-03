#!/bin/bash
set -e

echo "[*] Démarrage rsyslog"
/usr/sbin/rsyslogd &

echo "[*] Démarrage SSH"
/usr/sbin/sshd

echo "[*] Démarrage PHP-FPM"
/usr/sbin/php-fpm8.4 --nodaemonize &

echo "[*] Démarrage Nginx"
exec nginx -g "daemon off;"