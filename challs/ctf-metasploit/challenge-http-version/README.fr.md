Même principe que la reconnaissance SSH, pour le service web de l'instance :

```
msf6 > use auxiliary/scanner/http/http_version
msf6 auxiliary(scanner/http/http_version) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/http/http_version) > run
```
