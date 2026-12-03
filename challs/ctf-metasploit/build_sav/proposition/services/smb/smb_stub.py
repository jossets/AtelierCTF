#!/usr/bin/env python3
"""TCP reachability stub only; not an SMB protocol implementation."""
import socket, threading
def handle(c):
    with c:
        try:
            c.recv(1024)
            c.sendall(b"SMB training endpoint; protocol emulator not enabled\\n")
        except OSError:
            pass
with socket.create_server(("0.0.0.0", 1445), reuse_port=True) as s:
    print("[smb-stub] listening on 1445 (TCP only)", flush=True)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()
