#!/usr/bin/env python3
"""SSH identification-only endpoint. Not an SSH authentication server."""
import socket, threading
HOST, PORT = "0.0.0.0", 2222

def handle(c):
    with c:
        c.sendall(b"SSH-2.0-OpenSSH_7.2p2 Ubuntu-4ubuntu2.10\r\n")
        # Identification-only: close after receiving the client's identification.
        try:
            c.settimeout(3)
            c.recv(1024)
        except OSError:
            pass

with socket.create_server((HOST, PORT), reuse_port=True) as s:
    print(f"[ssh-banner] listening on {PORT}", flush=True)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()
