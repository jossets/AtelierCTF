Avant de penser à la porte dérobée, vérifiez si le service FTP accepte un compte anonyme.

```
msf6 > use auxiliary/scanner/ftp/ftp_anonymous
msf6 auxiliary(scanner/ftp/ftp_anonymous) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/ftp/ftp_anonymous) > run
```

(Le module s'appelait `auxiliary/scanner/ftp/anonymous` dans d'anciennes versions ; Metasploit vous redirige
automatiquement vers le nouveau nom.)

Une fois l'accès confirmé, listez et téléchargez depuis votre xterm :

```
$ ftp -n {{ box.main.host }}
ftp> user anonymous x
ftp> ls
ftp> get flag.txt -
```
