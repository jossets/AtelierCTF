#!/bin/sh
set -eu

pids=""

start_service() {
    name="$1"
    user="$2"
    script="$3"

    echo "[ctf] starting ${name} as ${user}: ${script}"
    runuser -u "$user" -- python3 "$script" &
    pids="$pids $!"
}

stop() {
    echo "[ctf] stopping services"
    for pid in $pids; do
        kill "$pid" 2>/dev/null || true
    done
    wait || true
}
trap stop TERM INT

start_service "ftp-emulator" ftp /opt/services/ftp/ftp_server.py
start_service "irc-banner-emulator" irc /opt/services/irc/irc_server.py
start_service "distcc-identification-stub" distcc /opt/services/distcc/distcc_stub.py
start_service "smb-identification-stub" samba /opt/services/smb/smb_stub.py
start_service "http" www /opt/services/http/http_server.py
start_service "mysql-identification-stub" mysql /opt/services/mysql/mysql_stub.py
start_service "ssh-banner-emulator" ssh /opt/services/ssh/ssh_banner.py

# Keep PID 1 alive while monitoring children. If a service exits, the
# container exits so the orchestrator can report/restart the failed target.
while :; do
    for pid in $pids; do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "[ctf] service process ${pid} exited; stopping container"
            exit 1
        fi
    done
    sleep 2
done
