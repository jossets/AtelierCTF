#!/bin/sh
# Écrit le flag (FLAG injecté par l'agent, docs/specs.md §5.3) dans le dossier de l'utilisateur sans privilège qui
# obtient le shell de la porte dérobée, puis lance le service. Doit tourner en root pour écouter sur le port 21.
set -eu

FLAG_FILE=/home/ftp/flag.txt
echo "${FLAG:-ESNA_metasploit_flag_manquant}" > "$FLAG_FILE"
chown ftp:ftp "$FLAG_FILE"
chmod 600 "$FLAG_FILE"

exec python3 /opt/vsftpd_234_emu.py
