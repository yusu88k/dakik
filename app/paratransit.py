"""Dolmuş and minibüs routes from İBB open data.

Routes come from the current GeoJSON files. There are no timetables or live positions:
these vehicles leave when full. The older İBB GTFS (valid until 2024) does list typical
headways per time window ("every 15 min from 06:00 to 10:00"); those are matched to the
routes by name and shown as typical frequency, clearly dated.
"""

import csv
import io
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from collector.iett import ISTANBUL

from .network import distance_m, fold

CELL_DEG = 0.004
KINDS = {
    "dolmus": ("taksi-dolmus-hatlari-verisi.geojson", "HAT_NO", "Dolmuş"),
    "minibus": ("minibus-hatlari-verisi.geojson", "HATNO", "Minibüs"),
}


def _simplify(points, step_m=25.0):
    """Keep a point every ~25 m: plenty for drawing and distance checks."""
    kept = [points[0]]
    for p in points[1:-1]:
        if distance_m(kept[-1][1], kept[-1][0], p[1], p[0]) >= step_m:
            kept.append(p)
    kept.append(points[-1])
    return [[round(lon, 5), round(lat, 5)] for lon, lat in kept]


STOPWORDS = {"mah", "mahallesi", "cad", "caddesi", "cd", "sk", "sokak", "ring", "metro", "meydan", "son", "durak"}
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
AGENCY_KIND = {"37": "minibus", "19": "dolmus"}


def tokens(text):
    return {t for t in re.split(r"[^0-9a-z]+", fold(text)) if len(t) > 1 and t not in STOPWORDS}


def read_old_gtfs(name, folder):
    path = folder / name
    if not path.exists():
        return []
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1254"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    delimiter = ";" if text[:2000].count(";") > text[:2000].count(",") else ","
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def minutes(clock):
    h, m = clock.split(":")[:2]
    return int(h) * 60 + int(m)


class Frequencies:
    """Typical headways per (kind, route) from the old GTFS, keyed for name matching."""

    def __init__(self, folder):
        folder = Path(folder)
        routes = {r["route_id"]: r for r in read_old_gtfs("routes.csv", folder)}
        days = {c["service_id"]: c for c in read_old_gtfs("calendar.csv", folder)}
        trips = {t["trip_id"]: t for t in read_old_gtfs("trips.csv", folder)}
        self.entries = []   # (kind, tokens, windows)
        windows = defaultdict(list)
        for f in read_old_gtfs("frequencies.csv", folder):
            trip = trips.get(f.get("trip_id"))
            route = routes.get(trip["route_id"]) if trip else None
            if not route or route.get("agency_id") not in AGENCY_KIND:
                continue
            try:
                start, end = minutes(f["start_time"]), minutes(f["end_time"])
                headway = max(1, round(int(f["headway_secs"]) / 60))
            except (KeyError, ValueError):
                continue
            service = days.get(trip.get("service_id"), {})
            active = tuple(service.get(d) == "1" for d in DAYS) if service else (True,) * 7
            windows[route["route_id"]].append((active, start, end, headway))
        for route_id, items in windows.items():
            route = routes[route_id]
            names = f"{route.get('route_short_name', '')} {route.get('route_long_name', '')}"
            self.entries.append((AGENCY_KIND[route["agency_id"]], tokens(names), sorted(set(items))))

    def match(self, kind, name):
        """Windows of the best name match, or None if nothing is similar enough.

        Every word of the route's name must appear in the old GTFS names (so
        "Eminönü - Nişantaşı" matches "Eminönü - Refik Saydam Cad - Nişantaşı");
        among those, the closest overall wins.
        """
        wanted = tokens(name)
        if not wanted:
            return None
        best, best_score = None, 0.0
        for entry_kind, entry_tokens, items in self.entries:
            if entry_kind != kind or not wanted <= entry_tokens:
                continue
            score = len(wanted) / len(wanted | entry_tokens)
            if score > best_score:
                best, best_score = items, score
        return best


def describe(windows, now):
    """Typical service right now, today's span and the next start, from headway windows."""
    weekday = now.weekday()
    today = [(s, e, h) for active, s, e, h in windows if active[weekday]]
    if not today:
        return None
    current = now.hour * 60 + now.minute
    running = [h for s, e, h in today if s <= current < e]
    later = sorted(s for s, _, _ in today if s > current)
    clock = lambda m: f"{(m // 60) % 24:02d}:{m % 60:02d}"
    return {
        "every": min(running) if running else None,
        "from": clock(min(s for s, _, _ in today)),
        "to": clock(max(e for _, e, _ in today)),
        "nextStart": clock(later[0]) if later and not running else None,
        "source": "2024",
    }


class Paratransit:
    def __init__(self, folder, old_gtfs=None):
        self.routes = {}               # key -> dict
        self.grid = defaultdict(set)   # cell -> keys
        self.frequencies = Frequencies(old_gtfs) if old_gtfs else None
        folder = Path(folder)
        for kind, (file_name, code_field, label) in KINDS.items():
            path = folder / file_name
            if not path.exists():
                continue
            for i, feature in enumerate(json.loads(path.read_text(encoding="utf-8"))["features"]):
                geometry = feature.get("geometry") or {}
                parts = geometry.get("coordinates") or []
                if geometry.get("type") == "LineString":
                    parts = [parts]
                parts = [_simplify(part) for part in parts if len(part) >= 2]
                if not parts:
                    continue
                props = feature.get("properties") or {}
                key = f"{kind}-{i}"
                name = (props.get("HAT_ADI") or props.get("GUZERGAH") or "").strip()
                self.routes[key] = {
                    "key": key, "kind": kind, "kindLabel": label,
                    "code": (props.get(code_field) or "").strip(),
                    "name": name,
                    "parts": parts,
                    "windows": self.frequencies.match(kind, name) if self.frequencies else None,
                }
                for part in parts:
                    for lon, lat in part:
                        self.grid[(int(lat // CELL_DEG), int(lon // CELL_DEG))].add(key)

    def nearby(self, lat, lon, radius_m=450, limit=8):
        reach = int(radius_m / 400) + 1
        cy, cx = int(lat // CELL_DEG), int(lon // CELL_DEG)
        keys = set()
        for dy in range(-reach, reach + 1):
            for dx in range(-reach, reach + 1):
                keys |= self.grid.get((cy + dy, cx + dx), set())
        found = []
        for key in keys:
            route = self.routes[key]
            d = min(distance_m(lat, lon, p[1], p[0]) for part in route["parts"] for p in part)
            if d <= radius_m:
                found.append((d, route))
        found.sort(key=lambda item: item[0])
        result, seen = [], set()
        for d, r in found:
            ident = (r["kind"], r["code"], r["name"])  # Two directions of one route count once.
            if ident in seen:
                continue
            seen.add(ident)
            result.append({"key": r["key"], "kind": r["kind"], "kindLabel": r["kindLabel"],
                           "code": r["code"], "name": r["name"], "distanceM": int(d),
                           "service": describe(r["windows"], datetime.now(ISTANBUL)) if r["windows"] else None})
        return result[:limit]

    def route(self, key):
        route = self.routes.get(key)
        if not route:
            return None
        result = {k: route[k] for k in ("key", "kind", "kindLabel", "code", "name", "parts")}
        result["service"] = describe(route["windows"], datetime.now(ISTANBUL)) if route["windows"] else None
        return result
