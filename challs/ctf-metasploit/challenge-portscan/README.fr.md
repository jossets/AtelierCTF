Avant de chercher des modules précis, un balayage de ports donne une vue d'ensemble de l'instance.

```
msf6 > use auxiliary/scanner/portscan/tcp
msf6 auxiliary(scanner/portscan/tcp) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/portscan/tcp) > set PORTS 1-10000
msf6 auxiliary(scanner/portscan/tcp) > run
```

Cochez les services que vous avez trouvés ouverts.
