Un module auxiliaire de reconnaissance identifie un service sans l'exploiter.

```
msf6 > use auxiliary/scanner/ssh/ssh_version
msf6 auxiliary(scanner/ssh/ssh_version) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/ssh/ssh_version) > run
```

Le module affiche la version du service. Entrez-la ci-dessous, exactement comme le module l'affiche.
