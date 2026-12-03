Before thinking about the backdoor, check whether the FTP service accepts an anonymous account.

```
msf6 > use auxiliary/scanner/ftp/ftp_anonymous
msf6 auxiliary(scanner/ftp/ftp_anonymous) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/ftp/ftp_anonymous) > run
```

(The module used to be named `auxiliary/scanner/ftp/anonymous` in older versions; Metasploit redirects you to the new
name automatically.)

Once access is confirmed, list and download from your xterm:

```
$ ftp -n {{ box.main.host }}
ftp> user anonymous x
ftp> ls
ftp> get flag.txt -
```
