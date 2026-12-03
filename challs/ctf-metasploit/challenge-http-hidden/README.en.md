A web server sometimes reveals more than it should. Look for folders not linked from the home page:

```
msf6 > use auxiliary/scanner/http/dir_scanner
msf6 auxiliary(scanner/http/dir_scanner) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/http/dir_scanner) > run
```

Two folders respond. Only one actually holds something useful — open both and compare:

```
$ curl {{ box.main.url }}backup/
$ curl {{ box.main.url }}hidden/
```
