#!/usr/bin/env python3
"""Identification-only TCP stub; does not implement the distcc protocol."""
import socket
with socket.create_server(("0.0.0.0", 3632), reuse_port=True) as s:
    print("[distcc-stub] listening on 3632", flush=True)
    while True:
        c, _ = s.accept()
        with c:
            c.sendall(b"distccd training endpoint (protocol emulator not enabled)\\n")
