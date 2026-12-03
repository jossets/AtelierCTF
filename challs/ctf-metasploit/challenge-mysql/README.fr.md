Le compte `admin` n'a que des droits de lecture, et pas le privilège `FILE` (impossible de lire ou écrire des fichiers
depuis SQL) : il n'y a pas de LFI caché ici, juste une base à consulter normalement.

Avec Metasploit :

```
msf6 > use auxiliary/admin/mysql/mysql_sql
msf6 auxiliary(admin/mysql/mysql_sql) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(admin/mysql/mysql_sql) > set USERNAME admin
msf6 auxiliary(admin/mysql/mysql_sql) > set PASSWORD <trouvé au challenge précédent>
msf6 auxiliary(admin/mysql/mysql_sql) > set SQL select * from boutique.secrets
msf6 auxiliary(admin/mysql/mysql_sql) > run
```

Ou directement depuis votre xterm, avec le client `mariadb` :

```
$ mariadb -h {{ box.main.host }} -u admin -p -e "select * from boutique.secrets"
```

Deux lignes apparaissent : une seule est le flag.
