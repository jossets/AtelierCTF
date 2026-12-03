Same idea as the SSH reconnaissance, for the instance's web service:

```
msf6 > use auxiliary/scanner/http/http_version
msf6 auxiliary(scanner/http/http_version) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/http/http_version) > run
```
