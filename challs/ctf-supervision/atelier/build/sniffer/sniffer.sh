#!/bin/bash


echo "[*] Sniff réseau en cours…"

tcpdump -i eth0 -w /pcap/labnet.pcap &
wait

echo "[*] Sniff terminés."