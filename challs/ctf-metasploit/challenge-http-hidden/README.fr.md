Un serveur web révèle parfois plus qu'il ne le voudrait. Cherchez les dossiers non liés depuis la page d'accueil :

```
msf6 > use auxiliary/scanner/http/dir_scanner
msf6 auxiliary(scanner/http/dir_scanner) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/http/dir_scanner) > run
```

Deux dossiers répondent. Un seul contient réellement quelque chose d'utile — ouvrez les deux et comparez :

```
$ curl {{ box.main.url }}backup/
$ curl {{ box.main.url }}hidden/
```
