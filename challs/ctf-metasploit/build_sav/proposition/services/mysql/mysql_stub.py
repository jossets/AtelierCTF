#!/usr/bin/env python3
"""TCP reachability stub only; not a MySQL wire-protocol implementation."""
import socket
with socket.create_server(("0.0.0.0", 3306), reuse_port=True) as s:
    print("[mysql-stub] listening on 3306", flush=True)
    while True:
        c, _ = s.accept()
        with c:
            c.sendall(b"MySQL training endpoint; protocol emulator not enabled\\n")
