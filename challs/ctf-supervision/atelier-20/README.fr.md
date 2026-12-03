Sur le host, identifiez le bridge qui correspond à atelier_labnet
```
docker network inspect atelier_labnet : grep Id
```
Docker crée automatiquement l’interface Linux avec les 12 premiers caractères de l’ID
```
ip link | grep br-b6caf072e957
```

Lancez un tcpdump dans un shell
```
sudo tcpdump -i br-b6caf072e957 -w labnet.pcap
```

Et relancez l'atelier dans un second shell 

Installez et utilisez wireshark pour identifier:
- les endpoints
- les flux entre ces endpoints
