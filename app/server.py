"""Dakik web app server: python -m app.server

Serves the web app from web/ and a JSON API built only from the collector's database
and the static network, so users never cause extra requests to the IETT position API.
"""

import argparse
import json
import mimetypes
import sqlite3
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from collector.run import DEFAULT_DB, DEFAULT_LINES, read_lines

from .board import AlertCache, Board, ModelCache, ScheduleCache
from .network import Network
from .paratransit import Paratransit
from .accuracy import AccuracyCache

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NETWORK_DB = ROOT / "data" / "network.sqlite"
CACHE_DB = ROOT / "data" / "app_cache.sqlite"
PORT = 8765

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".txt": "text/plain; charset=utf-8",
}
LONG_CACHE = ("/fonts/", "/vendor/")


def _float(params, name):
    try:
        return float(params.get(name, [""])[0])
    except ValueError:
        return None


def _pair(text):
    try:
        lat, lon = (float(x) for x in text.split(","))
        return lat, lon
    except (AttributeError, ValueError):
        return None


def make_handler(board, network, paratransit, accuracy):
    started = time.time()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, status, body, content_type, cache="no-store"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _static(self, path):
            relative = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (WEB / relative).resolve()
            if WEB.resolve() not in target.parents and target != WEB.resolve():
                self._json({"error": "not found"}, 404)
                return
            if not target.is_file():
                # Client-side routes (/durak/123, /hat/146T) all load the app shell.
                target = WEB / "index.html"
            content_type = TYPES.get(target.suffix, mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            cache = "public, max-age=604800, immutable" if any(p in path for p in LONG_CACHE) else "no-cache"
            self._send(200, target.read_bytes(), content_type, cache)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            url = urlparse(self.path)
            path = unquote(url.path)
            params = parse_qs(url.query)
            if not path.startswith("/api/"):
                self._static(path)
                return
            try:
                self._api(path, params)
            except sqlite3.Error as exc:
                self._json({"error": f"Veri okunamadı: {exc}"}, 503)

        def _api(self, path, params):
            parts = [p for p in path.split("/") if p][1:]  # drop "api"
            name = parts[0] if parts else ""
            if name == "nearby":
                lat, lon = _float(params, "lat"), _float(params, "lon")
                if lat is None or lon is None:
                    self._json({"error": "lat ve lon gerekli"}, 400)
                    return
                self._json({"stops": board.nearby(lat, lon)})
            elif name == "stop" and len(parts) == 2:
                result = board.stop_board(parts[1])
                self._json(result if result else {"error": "Durak bulunamadı"}, 200 if result else 404)
            elif name == "line" and len(parts) == 2:
                code = parts[1].upper() if parts[1].upper() in network.by_line else parts[1]
                result = board.line_view(code, params.get("rota", [None])[0])
                self._json(result if result else {"error": "Hat bulunamadı"}, 200 if result else 404)
            elif name == "search":
                query = params.get("q", [""])[0][:60]
                self._json(network.search(query, _float(params, "lat"), _float(params, "lon")))
            elif name == "vehicles":
                box = params.get("bbox", [""])[0].split(",")
                try:
                    west, south, east, north = (float(x) for x in box)
                except ValueError:
                    self._json({"error": "bbox gerekli"}, 400)
                    return
                self._json({"v": board.vehicles_in(west, south, east, north)})
            elif name == "plan":
                origin, target = _pair(params.get("from", [""])[0]), _pair(params.get("to", [""])[0])
                if not origin or not target:
                    self._json({"error": "from ve to gerekli"}, 400)
                    return
                self._json(board.plan(*origin, *target))
            elif name == "paratransit" and len(parts) == 1:
                lat, lon = _float(params, "lat"), _float(params, "lon")
                if lat is None or lon is None:
                    self._json({"error": "lat ve lon gerekli"}, 400)
                    return
                self._json({"routes": paratransit.nearby(lat, lon)})
            elif name == "paratransit" and len(parts) == 2:
                route = paratransit.route(parts[1])
                self._json(route if route else {"error": "Bulunamadı"}, 200 if route else 404)
            elif name == "accuracy":
                self._json(accuracy.get())
            elif name == "coverage":
                self._json(board.coverage())
            elif name == "status":
                self._json({"uptime": int(time.time() - started), "stops": len(network.stops),
                            "lines": len(network.lines), "modelReady": board.models.get() is not None})
            else:
                self._json({"error": "Bulunamadı"}, 404)

        def log_message(self, *args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Dakik web app.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--lines", default=str(DEFAULT_LINES))
    parser.add_argument("--network", default=str(NETWORK_DB))
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    for needed in (args.db, args.network):
        if not Path(needed).exists():
            raise SystemExit(f"Missing {needed}. Run the collector and `python -m network.build` first.")

    study = read_lines(args.lines)
    db_uri = f"file:{Path(args.db).as_posix()}?mode=ro"
    network = Network(args.network)
    models = ModelCache(db_uri, study)
    alerts = AlertCache()
    board = Board(network, models, ScheduleCache(CACHE_DB), alerts, db_uri, str(args.db), study)
    paratransit = Paratransit(ROOT / "data" / "raw" / "dolmus", ROOT / "data" / "raw" / "gtfs_old")
    models.start()
    alerts.start()

    try:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(board, network, paratransit, AccuracyCache(db_uri, study)))
    except OSError:
        raise SystemExit(f"Port {args.port} is busy. Is Dakik already open?")
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Dakik: {url}  (kapatmak için bu pencereyi kapat)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
