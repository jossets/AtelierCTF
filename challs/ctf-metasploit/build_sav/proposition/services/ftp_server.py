#!/usr/bin/env python3
"""Small FTP training emulator: banner, anonymous login and read-only listing.

It is intentionally not a real vsftpd build and does not implement the
vsftpd 2.3.4 backdoor. Use the existing vsftpd_234_emu.py supplied by the
course author if the exploit demonstration is part of the lab.
"""
import os
import socket
import threading

HOST, PORT = "0.0.0.0", 2121
FILES = {
    "welcome.txt": "ESNA_ftp_anonymous\n",
    "readme.txt": "Training FTP service. Anonymous read-only access.\n",
}

def handle(conn, addr):
    cwd = "/"
    logged_in = False
    data_port = None
    with conn:
        def send(line):
            conn.sendall((line + "\r\n").encode())
        send("220 (vsFTPd 2.3.4)")
        buf = b""
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                cmd, _, arg = line.partition(" ")
                cmd = cmd.upper()
                if cmd == "USER":
                    send("331 Please specify the password.")
                elif cmd == "PASS":
                    logged_in = True
                    send("230 Login successful.")
                elif cmd == "SYST":
                    send("215 UNIX Type: L8")
                elif cmd == "FEAT":
                    send("211-Features")
                    send(" EPRT")
                    send(" EPSV")
                    send(" PASV")
                    send("211 End")
                elif cmd == "PWD":
                    send(f'257 "{cwd}"')
                elif cmd == "TYPE":
                    send("200 Switching to Binary mode.")
                elif cmd == "CWD":
                    send("250 Directory successfully changed.")
                elif cmd == "PASV":
                    # Passive data channels are deliberately not implemented.
                    send("502 Passive data mode unavailable in this training stub.")
                elif cmd in ("LIST", "NLST", "RETR"):
                    if not logged_in:
                        send("530 Please login with USER and PASS.")
                    elif cmd == "RETR" and arg in FILES:
                        send("425 Use passive mode; data channel disabled.")
                    else:
                        send("502 Data transfer command unavailable in this training stub.")
                elif cmd == "NOOP":
                    send("200 NOOP ok.")
                elif cmd == "QUIT":
                    send("221 Goodbye.")
                    return
                else:
                    send("502 Command not implemented.")
threading.Thread
with socket.create_server((HOST, PORT), reuse_port=True) as server:
    print(f"[ftp] listening on {PORT}", flush=True)
    while True:
        conn, addr = server.accept()
        threading.Thread(target=handle, args=(conn, addr), daemon=True).start()
