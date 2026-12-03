#!/bin/bash

VICTIM="http://service"
DURATION=600
END=$((SECONDS + DURATION))

echo "[*] Générateur de trafic HTTP actif (10 min)"

random_user_agent() {
    AGENTS=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        "Mozilla/5.0 (X11; Linux x86_64)"
        "curl/8.0"
        "Wget/1.21"
        "sqlmap/1.6"
        "Nmap NSE"
        "Python-urllib/3.10"
    )
    echo "${AGENTS[$RANDOM % ${#AGENTS[@]}]}"
}

crawler_loop() {
    while [ $SECONDS -lt $END ]; do
        UA=$(random_user_agent)
        echo "[CRAWLER] Hit"
        curl -A "$UA" -s "$VICTIM/" >/dev/null
        curl -A "$UA" -s "$VICTIM/index.php" >/dev/null
        curl -A "$UA" -s "$VICTIM/upload.php" >/dev/null
        curl -A "$UA" -s "$VICTIM/?file=index.php" >/dev/null
        sleep 4
    done
}

xss_loop() {
    PAYLOADS=(
        "<script>alert(1)</script>"
        "\"><svg/onload=alert(2)>"
        "<img src=x onerror=alert(3)>"
        "'\"><script>alert('XSS')</script>"
    )
    while [ $SECONDS -lt $END ]; do
        P=${PAYLOADS[$RANDOM % ${#PAYLOADS[@]}]}
        UA=$(random_user_agent)
        curl -A "$UA" -s "$VICTIM/?q=$P" >/dev/null
        echo "[XSS] Payload envoyé : $P"
        sleep 5
    done
}

fuzz_loop() {
    while [ $SECONDS -lt $END ]; do
        KEY=$(tr -dc 'a-z' </dev/urandom | head -c 5)
        VAL=$(tr -dc 'a-z0-9' </dev/urandom | head -c 8)
        UA=$(random_user_agent)
        curl -A "$UA" -s "$VICTIM/?$KEY=$VAL" >/dev/null
        echo "[FUZZ] ?$KEY=$VAL"
        sleep 3
    done
}

invalid_paths_loop() {
    PATHS=("admin" "login" "wp-admin" "phpmyadmin" "secret" "hidden" "private")
    while [ $SECONDS -lt $END ]; do
        P=${PATHS[$RANDOM % ${#PATHS[@]}]}
        UA=$(random_user_agent)
        curl -A "$UA" -s "$VICTIM/$P" >/dev/null
        echo "[404] Hit : /$P"
        sleep 4
    done
}

post_loop() {
    while [ $SECONDS -lt $END ]; do
        DATA="msg=$(tr -dc 'a-z' </dev/urandom | head -c 12)"
        UA=$(random_user_agent)
        curl -A "$UA" -s -X POST -d "$DATA" "$VICTIM/upload.php" >/dev/null
        echo "[POST] $DATA"
        sleep 6
    done
}

crawler_loop &
xss_loop &
fuzz_loop &
invalid_paths_loop &
post_loop &

wait

echo "[*] Trafic HTTP terminé."
