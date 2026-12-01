"""Local live map of collected buses: python -m viewer.server

Reads only the collector's database, so it never spends the IETT request quota.
"""

import argparse
import json
import math
import sqlite3
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from collector.iett import ISTANBUL
from collector.run import DEFAULT_DB, DEFAULT_LINES, read_lines
from predict.model import (
    TERMINAL_RADIUS_M, band_of, build_model, live_state, to_epoch,
)
from predict.routes import load_routes

HERE = Path(__file__).resolve().parent
PORT = 8765
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# Fleet is polled every 65 s and the source updates about every 63 s, so a
# healthy vehicle is at most about two and a half minutes old.
LIVE_SECONDS = 180
LOOKBACK = timedelta(minutes=10)
MIN_MOVE_METERS = 15
MODEL_REFRESH_SECONDS = 1800
PASSED_MARGIN_M = 20


def distance_m(lat1, lon1, lat2, lon2):
    """Short-distance approximation, plenty for heading decisions."""
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return 6_371_000 * math.hypot(x, y)


def bearing_deg(lat1, lon1, lat2, lon2):
    """Compass bearing from the first point to the second, 0 = north."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_lon = math.radians(lon2 - lon1)
    y = math.sin(d_lon) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lon)
    return round((math.degrees(math.atan2(y, x)) + 360) % 360)


def live_vehicles(conn, lines, now):
    """Latest position of each vehicle whose signal is fresh, plus a count of stale ones."""
    since = (now - LOOKBACK).strftime(TIME_FORMAT)
    marks = ",".join("?" * len(lines))
    rows = conn.execute(
        "SELECT kapino, line, direction_label, lat, lon, speed_kmh, seen_at FROM positions"
        f" WHERE line IN ({marks}) AND seen_at >= ? ORDER BY seen_at",
        (*lines, since),
    ).fetchall()

    tracks = {}
    for row in rows:
        tracks.setdefault(row[0], []).append(row)

    vehicles = []
    stale = 0
    for kapino, track in tracks.items():
        _, line, direction, lat, lon, speed, seen_at = track[-1]
        seen = datetime.strptime(seen_at, TIME_FORMAT).replace(tzinfo=ISTANBUL)
        age = max(0, int((now - seen).total_seconds()))
        if age > LIVE_SECONDS:
            stale += 1
            continue

        heading = None
        for earlier in reversed(track[:-1]):
            if distance_m(earlier[3], earlier[4], lat, lon) >= MIN_MOVE_METERS:
                heading = bearing_deg(earlier[3], earlier[4], lat, lon)
                break

        vehicles.append({
            "kapino": kapino,
            "line": line,
            "direction": direction,
            "lat": lat,
            "lon": lon,
            "speed": speed,
            "age": age,
            "heading": heading,
        })

    vehicles.sort(key=lambda v: (v["line"], v["age"]))
    return {"vehicles": vehicles, "stale": stale, "liveSeconds": LIVE_SECONDS}


def line_stops(conn, line):
    rows = conn.execute(
        "SELECT direction, seq, stop_code, stop_name, lat, lon FROM line_stops"
        " WHERE line = ? AND snapshot_date = (SELECT MAX(snapshot_date) FROM line_stops WHERE line = ?)"
        " AND lat IS NOT NULL AND lon IS NOT NULL ORDER BY direction, seq",
        (line, line),
    ).fetchall()
    return [
        {"direction": d, "seq": seq, "code": code, "name": name, "lat": lat, "lon": lon}
        for d, seq, code, name, lat, lon in rows
    ]


class ModelCache:
    """Rebuilds the arrival model in the background so requests never wait for it."""

    def __init__(self, db_uri, lines):
        self._db_uri = db_uri
        self._lines = set(lines)
        self._lock = threading.Lock()
        self._state = None  # (routes, model, built_at_epoch)
        self.error = None

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn = sqlite3.connect(self._db_uri, uri=True)
                try:
                    routes = load_routes(conn, self._lines)
                    model = build_model(conn, routes)
                finally:
                    conn.close()
                with self._lock:
                    self._state = (routes, model, time.time())
                self.error = None
            except Exception as exc:  # Keep serving the previous model.
                self.error = str(exc)
            time.sleep(MODEL_REFRESH_SECONDS)

    def get(self):
        with self._lock:
            return self._state


def stop_arrivals(conn, routes, model, lines, code, now):
    """Live buses heading to stop `code`, with predicted minutes until they arrive."""
    targets = [
        (route, i) for route in routes.values() if route.line in lines
        for i, stop in enumerate(route.stops) if stop.code == code
    ]
    if not targets:
        return None
    first_route, first_index = targets[0]
    serving = sorted({route.line for route, _ in targets})

    since = (now - LOOKBACK).strftime(TIME_FORMAT)
    marks = ",".join("?" * len(serving))
    rows = conn.execute(
        "SELECT kapino, line, seen_at, lat, lon, speed_kmh, route_code FROM positions"
        f" WHERE line IN ({marks}) AND seen_at >= ? ORDER BY seen_at",
        (*serving, since),
    ).fetchall()
    tracks = {}
    for kapino, line, seen_at, lat, lon, speed, route_code in rows:
        tracks.setdefault((kapino, line), []).append((to_epoch(seen_at), lat, lon, speed, route_code))

    now_epoch = now.timestamp()
    band = band_of(now_epoch)
    arrivals = []
    for (kapino, line), track in tracks.items():
        age = max(0, int(now_epoch - track[-1][0]))
        if age > LIVE_SECONDS:
            continue
        state = live_state([r for r, _ in targets if r.line == line] or [], track)
        if state is None:
            continue
        route, along = state
        upcoming = [
            i for r, i in targets
            if r is route and route.stops[i].dist > along + PASSED_MARGIN_M
        ]
        if not upcoming:
            continue
        target = min(upcoming)
        low, typical, high = (max(0.0, part - age) for part in model.eta(route, along, target, band))
        speed = track[-1][3]
        arrivals.append({
            "kapino": kapino,
            "line": line,
            "towards": route.stops[-1].name,
            "minutes": round(typical / 60),
            "low": int(low // 60),
            "high": int(-(-high // 60)),
            "distanceM": int(route.stops[target].dist - along),
            "stopsAway": target - route.segment_at(along),
            "age": age,
            "atTerminal": along < TERMINAL_RADIUS_M and (speed is None or speed < 3),
        })

    arrivals.sort(key=lambda a: a["minutes"])
    return {
        "stop": {"code": code, "name": first_route.stops[first_index].name},
        "lines": serving,
        "arrivals": arrivals,
        "modelSamples": model.sample_count,
    }


def line_names(conn, lines):
    names = dict(conn.execute(
        "SELECT line, name FROM lines WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM lines)"
    ).fetchall())
    return [{"code": line, "name": names.get(line, "")} for line in lines]


def make_handler(db_path, lines, models):
    page = (HERE / "index.html").read_bytes()
    db_uri = f"file:{Path(db_path).as_posix()}?mode=ro"

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                self._send(200, page, "text/html; charset=utf-8")
                return
            if not url.path.startswith("/api/"):
                self._json({"error": "not found"}, 404)
                return

            try:
                conn = sqlite3.connect(db_uri, uri=True)
            except sqlite3.Error as exc:
                self._json({"error": f"database: {exc}"}, 503)
                return
            try:
                if url.path == "/api/vehicles":
                    self._json(live_vehicles(conn, lines, datetime.now(ISTANBUL)))
                elif url.path == "/api/lines":
                    self._json(line_names(conn, lines))
                elif url.path == "/api/stops":
                    line = parse_qs(url.query).get("line", [""])[0]
                    if line not in lines:
                        self._json({"error": "unknown line"}, 400)
                    else:
                        self._json(line_stops(conn, line))
                elif url.path == "/api/stop_eta":
                    state = models.get()
                    if state is None:
                        message = models.error or "Tahmin modeli hazırlanıyor, birkaç saniye sonra tekrar dene."
                        self._json({"error": message}, 503)
                        return
                    routes, model, _ = state
                    code = parse_qs(url.query).get("code", [""])[0]
                    result = stop_arrivals(conn, routes, model, lines, code, datetime.now(ISTANBUL))
                    if result is None:
                        self._json({"error": "unknown stop"}, 404)
                    else:
                        self._json(result)
                else:
                    self._json({"error": "not found"}, 404)
            except sqlite3.Error as exc:
                self._json({"error": f"database: {exc}"}, 503)
            finally:
                conn.close()

        def log_message(self, *args):
            pass  # Keep the console quiet; requests arrive every few seconds.

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Live map of collected buses.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--lines", default=str(DEFAULT_LINES))
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if not Path(args.db).exists():
        raise SystemExit(f"No database yet: {args.db}. Start the collector first.")

    lines = read_lines(args.lines)
    models = ModelCache(f"file:{Path(args.db).as_posix()}?mode=ro", lines)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.db, lines, models))
    except OSError:
        raise SystemExit(f"Port {args.port} is busy. Is the map already open?")

    models.start()
    url = f"http://127.0.0.1:{args.port}/"
    if sys.stdout is not None:  # Redirected output on Windows defaults to cp1252.
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"Canlı harita: {url}  (kapatmak için bu pencereyi kapat)")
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
