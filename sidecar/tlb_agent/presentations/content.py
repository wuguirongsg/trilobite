"""An unprivileged, lease-scoped resource origin, separate from the API server."""
from __future__ import annotations

import atexit
import hashlib
import json
from html.parser import HTMLParser
import mimetypes
import re
from pathlib import Path
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from .schema import relative_path
from .store import digest_tree


class Externalize(HTMLParser):
    """Move inline source to package files; CSP never needs unsafe-inline scripts."""
    def __init__(self, directory: Path):
        super().__init__(convert_charrefs=False)
        self.directory, self.parts, self.capture, self.data = directory, [], None, []
        self.count = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"} and not dict(attrs).get("src"):
            self.capture, self.data = (tag, attrs), []
        else:
            self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if self.capture and tag == self.capture[0]:
            self.count += 1
            path = f"__presentation/inline-{self.count}.{'js' if tag == 'script' else 'css'}"
            (self.directory / path).write_text("".join(self.data), encoding="utf-8")
            if tag == "script":
                script_type = ' type="module"' if dict(self.capture[1]).get("type") == "module" else ""
                self.parts.append(f'<script{script_type} src="{path}"></script>')
            else:
                self.parts.append(f'<link rel="stylesheet" href="{path}">')
            self.capture = None
        else:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        (self.data if self.capture else self.parts).append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")

    def handle_comment(self, data):
        if not self.capture:
            self.parts.append(f"<!--{data}-->")

    def handle_decl(self, decl):
        self.parts.append(f"<!{decl}>")


def prepare_html(directory: Path, entry: str):
    parser = Externalize(directory)
    parser.feed((directory / entry).read_text(encoding="utf-8"))
    if parser.capture:
        raise ValueError("unclosed inline script/style")
    prefix = ('<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
              '<link rel="stylesheet" href="__presentation/presentation.css">'
              '<script src="__presentation/runtime.js"></script>')
    html = "".join(parser.parts)
    if re.search(r"<head\b[^>]*>", html, flags=re.I):
        html = re.sub(r"(<head\b[^>]*>)", lambda match: match[0] + prefix, html, count=1, flags=re.I)
    elif re.search(r"<html\b[^>]*>", html, flags=re.I):
        html = re.sub(r"(<html\b[^>]*>)", lambda match: match[0] + "<head>" + prefix + "</head>", html, count=1, flags=re.I)
    else:
        html = "<!doctype html><html><head>" + prefix + "</head><body>" + html + "</body></html>"
    (directory / entry).write_text(html, encoding="utf-8")


class ContentOrigin:
    def __init__(self):
        origin = self
        self.leases = {}
        self.lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                try:
                    lease, name = unquote(urlsplit(self.path).path).lstrip("/").split("/", 1)
                    relative_path(name) if not name.startswith("__presentation/") else relative_path(name.removeprefix("__presentation/"))
                    with origin.lock:
                        value = origin.leases.get(lease)
                    if not value or value["expires"] < time.time() or name not in value["hashes"]:
                        raise ValueError("expired resource")
                    file = value["path"] / name
                    if file.is_symlink() or not file.resolve().is_relative_to(value["path"].resolve()):
                        raise ValueError("invalid resource")
                    raw = file.read_bytes()
                    if hashlib.sha256(raw).hexdigest() != value["hashes"][name]:
                        raise ValueError("resource changed")
                    base = f"http://127.0.0.1:{origin.port}/{lease}/"
                    self.send_response(200)
                    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
                    self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Content-Security-Policy", f"default-src 'none'; script-src {base}; "
                        f"style-src {base} 'unsafe-inline'; img-src {base} data: blob:; font-src {base}; "
                        f"worker-src {base} blob:; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
                    self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
                    self.end_headers()
                    self.wfile.write(raw)
                except (ValueError, OSError):
                    self.send_error(404)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True, name="presentation-assets").start()
        atexit.register(self.server.server_close)

    def lease(self, path: Path, entry: str):
        key = secrets.token_hex(32)
        with self.lock:
            self.leases[key] = {"path": path, "hashes": digest_tree(path), "expires": time.time() + 3600}
        return key, f"http://127.0.0.1:{self.port}/{key}/{entry}"

    def revoke(self, key):
        with self.lock:
            self.leases.pop(key, None)

    def close(self):
        with self.lock:
            self.leases.clear()
        self.server.shutdown()
        self.server.server_close()
        atexit.unregister(self.server.server_close)

    def touch(self, key):
        with self.lock:
            value = self.leases.get(key)
            if value is None:
                return False
            value["expires"] = time.time() + 300
            return True

    def document(self, path: Path, entry: str, key: str):
        base = f"http://127.0.0.1:{self.port}/{key}/"
        wasm = " 'wasm-unsafe-eval'" if json.loads((path / "manifest.json").read_text(encoding="utf-8")).get("wasm") else ""
        policy = (f"default-src 'none'; script-src {base}{wasm}; style-src {base} 'unsafe-inline'; "
                  f"img-src {base} data: blob:; font-src {base}; worker-src {base} blob:; "
                  f"connect-src {base}; object-src 'none'; base-uri {base}; form-action 'none'; frame-src 'none'")
        guard = f'<meta http-equiv="Content-Security-Policy" content="{policy}"><base href="{base}">'
        html = (path / entry).read_text(encoding="utf-8")
        return re.sub(r"(<head\b[^>]*>)", lambda match: match[0] + guard, html, count=1, flags=re.I)
