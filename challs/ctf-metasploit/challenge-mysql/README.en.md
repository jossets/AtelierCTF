The `admin` account only has read rights, and not the `FILE` privilege (no reading or writing files from SQL): there's
no hidden LFI here, just a database to query normally.

With Metasploit:

```
msf6 > use auxiliary/admin/mysql/mysql_sql
msf6 auxiliary(admin/mysql/mysql_sql) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(admin/mysql/mysql_sql) > set USERNAME admin
msf6 auxiliary(admin/mysql/mysql_sql) > set PASSWORD <found in the previous challenge>
msf6 auxiliary(admin/mysql/mysql_sql) > set SQL select * from boutique.secrets
msf6 auxiliary(admin/mysql/mysql_sql) > run
```

Or straight from your xterm, with the `mariadb` client:

```
$ mariadb -h {{ box.main.host }} -u admin -p -e "select * from boutique.secrets"
```

Two rows show up: only one of them is the flag.
