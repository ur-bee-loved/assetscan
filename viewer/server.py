#!/usr/bin/env python3
"""assetscan viewer: the machines, programs and consent answers that assetscan
collected on USB sticks, as one web page, plus the master CSVs Export.ps1 makes.

Standard library only. It reads the run folders in DATA/runs (the same layout as
assetscan-data on the stick) and writes only one thing: run folders uploaded from
the page, each one checked first and stored under its own name. Nothing on the
page can change or delete a run that is already there.

All URLs are relative, so it works at / and under a path prefix behind a reverse
proxy (the Pi hub serves it at /assetscan/). Under systemd
(deploy/assetscan-viewer.service, Type=notify) it reports when it is listening
and stops cleanly on SIGTERM.
"""

import argparse
import json
import mimetypes
import os
import signal
import socket
import sys
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import inventory as inv

PROG = "assetscan-viewer"
VERSION = "1.0.0"
APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
DEFAULT_PORT = 8767
MAX_POST = 2 * inv.MAX_RUN + 64 * 1024
DELIMITERS = {"comma": ",", "semicolon": ";"}

CSP = ("default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data:; "
       "style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def die(msg, code=1):
    print(f"{PROG}: error: {msg}", file=sys.stderr)
    sys.exit(code)


def sd_notify(state):
    """Send state lines ("READY=1", "STATUS=...") to systemd when it started us
    with Type=notify. Does nothing otherwise."""
    addr = os.environ.get("NOTIFY_SOCKET", "")
    if not addr.startswith(("/", "@")):
        return
    if addr[0] == "@":
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(addr)
            sock.sendall(state.encode("utf-8"))
    except OSError as exc:
        print(f"{PROG}: warning: cannot notify systemd: {exc}", file=sys.stderr)


class Terminated(Exception):
    """Raised in the main thread on SIGTERM, which is how systemd stops a service."""


def raise_terminated(signum, frame):
    raise Terminated


def same_origin(headers):
    """Refuse requests that another site makes the browser send. The JSON content type the
    POST requires also makes a cross-site browser ask first, which this server never allows."""
    site = headers.get("Sec-Fetch-Site")
    if site and site != "same-origin":
        return False
    origin = headers.get("Origin")
    if not origin:
        return True
    # Names only: nginx forwards Host without the port ($host) while Origin keeps it.
    host = urllib.parse.urlsplit("//" + headers.get("Host", "")).hostname
    return urllib.parse.urlsplit(origin).hostname == host


def make_handler(data_dir, web_dir=WEB_DIR, quiet=False):
    web_root = Path(web_dir).resolve()
    runs_dir = Path(data_dir) / "runs"
    inventory = inv.Inventory(runs_dir)

    def status(query):
        return {"name": "assetscan", "version": VERSION, "data": str(Path(data_dir).name), **inventory.status()}

    def machine(query):
        found = inventory.machine(query.get("key", ""))
        if found is None:
            raise ApiError(HTTPStatus.NOT_FOUND, "no machine with that key")
        return found

    routes = {
        "/api/status": status,
        "/api/machines": lambda q: {"machines": inventory.machines()},
        "/api/machine": machine,
        "/api/software": lambda q: {"software": inventory.software()},
        "/api/consents": lambda q: {"consents": inventory.consents()},
        "/api/runs": lambda q: {"runs": inventory.run_names()},
    }

    class Handler(BaseHTTPRequestHandler):
        server_version = f"{PROG}/{VERSION}"

        def version_string(self):
            return self.server_version

        def log_message(self, fmt, *args):
            if not quiet:
                sys.stderr.write(f"{self.address_string()} - {fmt % args}\n")

        def common_headers(self, ctype, length):
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CSP)

        def send_json(self, code, payload, head=False):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.common_headers("application/json; charset=utf-8", len(body))
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def send_csv(self, name, query, head=False):
            if name not in inv.EXPORTS:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": f"no export named {name}"}, head)
            delimiter = DELIMITERS.get(query.get("delimiter", "comma"))
            if delimiter is None:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "delimiter must be comma or semicolon"}, head)
            body = inventory.export(name, delimiter)
            self.send_response(HTTPStatus.OK)
            self.common_headers("text/csv; charset=utf-8", len(body))
            self.send_header("Content-Disposition", f'attachment; filename="{name}.csv"')
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def do_GET(self, head=False):
            parts = urllib.parse.urlsplit(self.path)
            query = {k: v[-1].strip() for k, v in urllib.parse.parse_qs(parts.query).items()}
            if parts.path.startswith("/api/export/") and parts.path.endswith(".csv"):
                return self.send_csv(parts.path[len("/api/export/"):-len(".csv")], query, head)
            route = routes.get(parts.path)
            if route is None:
                if parts.path.startswith("/api/"):
                    return self.send_json(HTTPStatus.NOT_FOUND, {"error": "not found"}, head)
                return self.serve_static(parts.path, head)
            try:
                return self.send_json(HTTPStatus.OK, route(query), head)
            except ApiError as exc:
                return self.send_json(exc.status, {"error": str(exc)}, head)

        def do_HEAD(self):
            self.do_GET(head=True)

        def refuse(self):
            self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_PUT = do_PATCH = do_DELETE = refuse

        def do_POST(self):
            """The only request that writes: api/import stores one uploaded run folder."""
            if urllib.parse.urlsplit(self.path).path != "/api/import":
                return self.refuse()
            if not same_origin(self.headers):
                return self.send_json(HTTPStatus.FORBIDDEN, {"error": "cross-site request refused"})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send application/json"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= MAX_POST:
                return self.send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE if length > MAX_POST else HTTPStatus.BAD_REQUEST,
                                      {"error": f"body must be 1 to {MAX_POST} bytes"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
            if not isinstance(body, dict):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "send a JSON object"})
            try:
                result = inv.store_run(runs_dir, body.get("run"), body.get("files"))
            except inv.ImportError_ as exc:
                return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
            except OSError as exc:
                return self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"cannot write the run: {exc.strerror or exc}"})
            self.send_json(HTTPStatus.CREATED if result == "imported" else HTTPStatus.OK, {"run": body["run"], "result": result})

        def serve_static(self, path, head=False):
            path = urllib.parse.unquote(path)
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (web_root / rel).resolve()
            if not target.is_relative_to(web_root) or not target.is_file():
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": "not found"}, head)
            body = target.read_bytes()
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/json":
                ctype += "; charset=utf-8"
            self.send_response(HTTPStatus.OK)
            self.common_headers(ctype, len(body))
            self.end_headers()
            if not head:
                self.wfile.write(body)

    return Handler


def add_help(parser):
    parser.add_argument("-h", "--h", "--help", action="help", help="show this help and exit")


def build_parser():
    env = os.environ.get
    p = argparse.ArgumentParser(prog=PROG, add_help=False, formatter_class=argparse.RawDescriptionHelpFormatter,
                                description="Serve a web page of the machines, programs and consent answers collected by assetscan.",
                                epilog="examples:\n"
                                       "  ./server.py --open                     the data/ folder next to this script\n"
                                       "  ./server.py -d /media/usb/assetscan-data  read a stick directly\n\n"
                                       "environment: AS_WEB_HOST AS_WEB_PORT AS_DATA\n\n"
                                       "exit status: 0 success, 1 error, 2 usage error, 130 interrupted")
    add_help(p)
    p.add_argument("-V", "--version", action="version", version=f"%(prog)s {VERSION}")
    p.add_argument("--host", default=env("AS_WEB_HOST", "127.0.0.1"),
                   help="address to listen on (env AS_WEB_HOST, default 127.0.0.1; 0.0.0.0 shares it on the LAN)")
    p.add_argument("-p", "--port", type=int, default=int(env("AS_WEB_PORT", str(DEFAULT_PORT))),
                   help=f"port (env AS_WEB_PORT, default {DEFAULT_PORT})")
    p.add_argument("-d", "--data", metavar="DIR", default=env("AS_DATA", str(APP_DIR / "data")),
                   help="folder holding runs/, laid out like assetscan-data on the stick (env AS_DATA, default ./data)")
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p.add_argument("-q", "--quiet", action="store_true", help="do not log requests")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    data = Path(args.data).expanduser()
    try:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(data, WEB_DIR, args.quiet))
    except OSError as exc:
        die(f"cannot listen on {args.host}:{args.port}: {exc.strerror or exc}")
    server.daemon_threads = True
    port = server.server_address[1]
    wildcard = args.host in ("", "0.0.0.0", "::")
    host = "localhost" if wildcard or args.host == "127.0.0.1" else args.host
    url = f"http://{host}:{port}/"
    state = "" if (data / "runs").is_dir() else " [no runs/ yet: import from the page]"
    print(f"{PROG} {VERSION}: {url}{' (all interfaces)' if wildcard else ''}  data: {data}{state}"
          f"{'  Ctrl-C to stop' if sys.stderr.isatty() else ''}", file=sys.stderr)
    if args.open:
        webbrowser.open(url)
    try:
        signal.signal(signal.SIGTERM, raise_terminated)
        sd_notify(f"READY=1\nSTATUS=listening on {args.host or '0.0.0.0'}:{port}, data {data}")
        server.serve_forever()
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except Terminated:
        return 0
    finally:
        sd_notify("STOPPING=1")
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
