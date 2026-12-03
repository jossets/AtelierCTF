# ESNA Metasploit CTF target — starter image

## Important scope and compatibility notes

This is a **buildable starter image**, not a fully exploit-ready Metasploitable
replacement. It provides independent unprivileged service processes and
several identification/discovery endpoints.

Implemented:
- HTTP static site on TCP/8080.
- FTP-like read-only greeting/login emulator on TCP/2121, banner `vsFTPd 2.3.4`.
- IRC identification emulator on TCP/6667, with an UnrealIRCd-like version line.
- SSH identification-only endpoint on TCP/2222, with an OpenSSH-like banner.

Stubs, not protocol implementations:
- DistCC on TCP/3632.
- SMB on TCP/1445 (not 139/445).
- MySQL on TCP/3306.

Not implemented:
- The vsftpd 2.3.4 backdoor/RCE behavior.
- UnrealIRCd backdoor/RCE behavior.
- DistCC protocol or command execution.
- SMB negotiation, shares, or Samba `usermap_script`.
- MySQL wire protocol.
- SSH authentication.

Do not mark challenges requiring those behaviors as operational until the
corresponding protocol implementation has been integrated and tested against
the exact Metasploit version used by students. In particular, a TCP banner
stub is not sufficient for an auxiliary scanner or exploit module that expects
a real application protocol.

## Build

```bash
docker build -t esna/ctf-metasploit:0.1.0 .
```

## Run

```bash
docker run --rm --name ctf-metasploit \
  --network ctf-metasploit-internal \
  esna/ctf-metasploit:0.1.0
```

Or use Compose:

```bash
docker compose build
docker compose up -d
docker compose logs -f
```

The Compose network is `internal: true` and no host ports are published.
Connect the CTF engine or student attack VM through the isolated network
arrangement used by your platform. If the engine requires a published port,
create an explicit, controlled mapping rather than exposing the target
services to the institution network.

## Ports

| Service | Container port | Account | Scope |
|---|---:|---|---|
| FTP emulator | 2121 | ftp (UID 2000) | Greeting/basic commands; no data transfer |
| IRC emulator | 6667 | irc (UID 2001) | Identification/PING |
| DistCC stub | 3632 | distcc (UID 2002) | TCP stub only |
| SMB stub | 1445 | samba (UID 2003) | TCP stub only |
| HTTP | 8080 | www (UID 2004) | Static site |
| MySQL stub | 3306 | mysql (UID 2005) | TCP stub only |
| SSH banner | 2222 | ssh (UID 2006) | Identification only |

Metasploit scanner modules support RPORT overrides for many services, but
verify each module's behavior before using the challenge. FTP exploit modules
may have additional assumptions about the control/data channels and backdoor
port; this emulator does not implement them.

## Security model

- Each service process runs under a dedicated unprivileged Unix account.
- Services use high ports where possible; no service needs root to bind.
- The image does not include compilers, package managers' caches, or external
  source downloads at runtime.
- The image is intentionally not privileged and has no Docker socket mount.
- This is a training target. Keep it on an isolated lab network.

The per-account model reduces accidental cross-service access, but it is not
equivalent to separate containers or a hardened sandbox. A service compromise
can still interact with the shared kernel and network namespace.

## Customization

- Replace the FTP emulator with the course's reviewed `vsftpd_234_emu.py`
  if that file implements the desired safe, bounded behavior.
- Add a protocol implementation only after testing it against the exact
  Metasploit scanner/module.
- Keep challenge flags out of service-readable paths unless the exercise
  explicitly requires that service to disclose them.
- Update `challenges-metasploit.md` to reflect only the functionality
  actually enabled in the image.
