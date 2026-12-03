Before reaching for specific modules, a port scan gives an overview of the instance.

```
msf6 > use auxiliary/scanner/portscan/tcp
msf6 auxiliary(scanner/portscan/tcp) > set RHOSTS {{ box.main.host }}
msf6 auxiliary(scanner/portscan/tcp) > set PORTS 1-10000
msf6 auxiliary(scanner/portscan/tcp) > run
```

Check the services you found open.
