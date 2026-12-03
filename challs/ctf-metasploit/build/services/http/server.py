#!/usr/bin/env python3
"""Site HTTP statique (``/var/www/html``) annoncé comme ``Apache/2.4.54``."""
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from atelier_listen import listening_socket

PORT = 80
ROOT = "/var/www/html"


class Handler(SimpleHTTPRequestHandler):
    server_version = "Apache/2.4.54"
    sys_version = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def version_string(self) -> str:
        return self.server_version


def main() -> None:
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler, bind_and_activate=False)
    httpd.socket.close()
    httpd.socket = listening_socket(PORT)
    httpd.server_address = httpd.socket.getsockname()
    httpd.daemon_threads = True
    print(f"[http] Apache/2.4.54 (émulé) sur {PORT}, uid {os.getuid()}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
