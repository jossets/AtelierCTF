An auxiliary scanner module identifies a service without exploiting it.

```
msf6 > use auxiliary/scanner/ssh/ssh_version
msf6 auxiliary(scanner/ssh/ssh_version) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/ssh/ssh_version) > run
```

The module prints the service's version. Enter it below, exactly as the module displays it.
