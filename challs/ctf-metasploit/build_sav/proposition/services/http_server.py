#!/usr/bin/env python3
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os

os.chdir("/var/www/html")

class Handler(SimpleHTTPRequestHandler):
    server_version = "Apache/2.4.54"
    sys_version = ""

ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
