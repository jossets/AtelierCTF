from scapy.all import *

pkts = rdpcap("labnet.pcap")

# SSH brute force (TCP 22)
ssh = [p for p in pkts if p.haslayer(TCP) and p[TCP].dport == 22]

print(f"Tentatives SSH: {len(ssh)}")

# HTTP
http = [p for p in pkts if p.haslayer(TCP) and p[TCP].dport == 80]

print(f"Requêtes HTTP: {len(http)}")

