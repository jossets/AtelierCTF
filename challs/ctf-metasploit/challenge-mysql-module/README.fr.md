Le service MySQL (port 3306) a un compte `admin`, mais un mot de passe trop simple. Trouvez le **chemin complet** du
module Metasploit qui teste un identifiant contre un serveur MySQL.

```
msf6 > search mysql login
msf6 > use auxiliary/scanner/mysql/mysql_login
msf6 auxiliary(scanner/mysql/mysql_login) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/mysql/mysql_login) > set USERNAME admin
msf6 auxiliary(scanner/mysql/mysql_login) > set PASSWORD <à vous de trouver>
msf6 auxiliary(scanner/mysql/mysql_login) > run
```

Gardez le mot de passe trouvé : il sert au [challenge suivant](#c-ctf-metasploit-mysql).
