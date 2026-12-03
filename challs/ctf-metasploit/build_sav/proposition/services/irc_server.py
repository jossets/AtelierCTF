#!/usr/bin/env python3
"""Minimal IRC identification emulator for safe banner/scanner exercises."""
import socket, threading
HOST, PORT = "0.0.0.0", 6667

def handle(c):
    with c:
        c.sendall(b":irc.training.local NOTICE AUTH :*** Looking up your hostname...\r\n")
        c.sendall(b":irc.training.local NOTICE AUTH :*** Found your hostname\r\n")
        buf = b""
        while True:
            data = c.recv(2048)
            if not data:
                return
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                upper = line.upper()
                if upper.startswith("NICK "):
                    nick = line.split(" ", 1)[1]
                    c.sendall(f":irc.training.local 001 {nick} :Welcome to the training IRC service\r\n".encode())
                    c.sendall(f":irc.training.local 004 {nick} irc.training.local UnrealIRCd-3.2.8.1 iowghraAsORVSxNCWqBzvdHt\r\n".encode())
                elif upper.startswith("PING "):
                    token = line.split(" ", 1)[1]
                    c.sendall(f":irc.training.local PONG irc.training.local :{token}\r\n".encode())
                elif upper.startswith("USER "):
                    pass
                elif upper == "QUIT":
                    return
                else:
                    c.sendall(b":irc.training.local NOTICE * :Training emulator\r\n")

with socket.create_server((HOST, PORT), reuse_port=True) as s:
    print(f"[irc] listening on {PORT}", flush=True)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()
