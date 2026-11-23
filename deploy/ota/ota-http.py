#!/usr/bin/env python3
"""Static file server for the Star Party OTA install site.

Binds to 127.0.0.1 only. Serves .ipa as application/octet-stream and
.plist as text/xml. Used by ota-publish.sh; stopped by ota-stop.sh via pidfile.
Never used for the live API tunnel.
"""
from __future__ import annotations

import argparse
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".ipa": "application/octet-stream",
        ".plist": "text/xml",
        ".html": "text/html",
        ".txt": "text/plain",
    }

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.log_date_time_string(), fmt % args))


def main() -> int:
    p = argparse.ArgumentParser(description="OTA static file server (127.0.0.1 only)")
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8780)
    p.add_argument("--dir", required=True)
    args = p.parse_args()
    root = os.path.abspath(args.dir)
    if not os.path.isdir(root):
        print(f"directory not found: {root}", file=sys.stderr)
        return 1
    os.chdir(root)
    httpd = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"ota-http listening on {args.bind}:{args.port} dir={root}", flush=True)
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
