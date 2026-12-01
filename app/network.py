"""Istanbul-wide static network held in memory: stops, lines, route variants, search."""

import json
import math
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from predict.routes import Route

GRID_DEG = 0.005  # About 550 m north-south.
WALK_M_PER_MIN = 75.0

FOLD = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u",
                      "ö": "o", "Ö": "o", "ç": "c", "Ç": "c", "â": "a", "î": "i", "û": "u"})


def fold(text):
    """Turkish-aware, accent-free, lower-case form for matching typed queries."""
    return (text or "").translate(FOLD).lower()


def distance_m(lat1, lon1, lat2, lon2):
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


@dataclass
class Stop:
    code: str
    name: str
    lat: float
    lon: float
    direction: str
    district: str
    smart: bool
    folded: str = ""


@dataclass
class Pattern:
    route_code: str
    line: str
    direction: str
    is_main: bool
    headsign: str
    origin: str
    length_m: float
    duration_s: float
    stops: list = field(default_factory=list)


class Network:
    def __init__(self, path):
        self.path = Path(path)
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        try:
            self.stops = {
                code: Stop(code, name, lat, lon, direction, district, bool(smart), fold(name))
                for code, name, lat, lon, direction, district, smart in conn.execute(
                    "SELECT code, name, lat, lon, direction, district, smart FROM stops")
            }
            self.lines = {
                code: {"code": code, "name": name, "lengthKm": km, "minutes": minutes}
                for code, name, km, minutes in conn.execute(
                    "SELECT code, name, length_km, trip_minutes FROM lines")
            }
            self.patterns = {}
            for row in conn.execute(
                "SELECT route_code, line, direction, is_main, headsign, origin, length_m, duration_s"
                " FROM patterns"
            ):
                self.patterns[row[0]] = Pattern(row[0], row[1], row[2], bool(row[3]), row[4], row[5],
                                                row[6] or 0.0, row[7] or 0.0)
            for route_code, stop_code in conn.execute(
                "SELECT route_code, stop_code FROM pattern_stops ORDER BY route_code, seq"
            ):
                self.patterns[route_code].stops.append(stop_code)
        finally:
            conn.close()

        self.by_stop = defaultdict(list)   # stop -> [(route_code, index)]
        self.by_line = defaultdict(list)   # line -> [route_code]
        for pattern in self.patterns.values():
            self.by_line[pattern.line].append(pattern.route_code)
            for i, code in enumerate(pattern.stops):
                self.by_stop[code].append((pattern.route_code, i))
            if pattern.line not in self.lines:
                self.lines[pattern.line] = {"code": pattern.line, "name": f"{pattern.origin} - {pattern.headsign}",
                                            "lengthKm": None, "minutes": None}
        for line in self.lines.values():
            line["folded"] = fold(line["code"] + " " + line["name"])

        self.grid = defaultdict(list)
        for stop in self.stops.values():
            if stop.code in self.by_stop:  # Only stops some line actually serves.
                self.grid[self._cell(stop.lat, stop.lon)].append(stop)
        self._routes = {}

    @staticmethod
    def _cell(lat, lon):
        return (int(lat // GRID_DEG), int(lon // GRID_DEG))

    # ---- geometry -------------------------------------------------------------------

    def route(self, route_code):
        """Prediction route for a variant, built on first use."""
        cached = self._routes.get(route_code)
        if cached is not None:
            return cached
        pattern = self.patterns[route_code]
        stops = [
            (i + 1, code, self.stops[code].name, self.stops[code].lat, self.stops[code].lon)
            for i, code in enumerate(pattern.stops) if code in self.stops
        ]
        route = Route(pattern.line, pattern.direction, stops)
        route.route_code = route_code
        route.headsign = pattern.headsign
        route.learnable = False
        if pattern.duration_s and route.length:
            # The official trip time includes stops; use it as the speed for unlearned lines.
            route.scheduled_speed = max(2.0, route.length / pattern.duration_s)
        self._routes[route_code] = route
        return route

    def main_routes(self, line):
        codes = [rc for rc in self.by_line.get(line, []) if self.patterns[rc].is_main]
        if not codes:  # Some lines have only numbered variants.
            codes = self.by_line.get(line, [])
        return [self.route(rc) for rc in codes]

    def shape(self, route_code):
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT coords FROM shapes WHERE route_code = ?", (route_code,)).fetchone()
        finally:
            conn.close()
        if row:
            return json.loads(row[0])
        pattern = self.patterns.get(route_code)
        if not pattern:
            return []
        return [[self.stops[c].lon, self.stops[c].lat] for c in pattern.stops if c in self.stops]

    # ---- stops ----------------------------------------------------------------------

    def nearby(self, lat, lon, radius_m=650, limit=12):
        cell_lat, cell_lon = self._cell(lat, lon)
        reach = int(radius_m / 550) + 1
        found = []
        for dy in range(-reach, reach + 1):
            for dx in range(-reach, reach + 1):
                for stop in self.grid.get((cell_lat + dy, cell_lon + dx), ()):
                    d = distance_m(lat, lon, stop.lat, stop.lon)
                    if d <= radius_m:
                        found.append((d, stop))
        found.sort(key=lambda item: item[0])
        return found[:limit]

    def stop_patterns(self, code):
        """[(Pattern, index)] for every variant serving the stop, main variants first."""
        items = [(self.patterns[rc], i) for rc, i in self.by_stop.get(code, [])]
        items.sort(key=lambda item: (not item[0].is_main, item[0].line))
        return items

    def stop_summary(self, code):
        """Lines, where they go, and the next stop, for direction labels."""
        stop = self.stops[code]
        lines = []
        heads = Counter()
        next_stops = Counter()
        next_codes = Counter()
        for pattern, i in self.stop_patterns(code):
            if pattern.line not in lines:
                lines.append(pattern.line)
            if pattern.is_main:
                heads[pattern.headsign] += 1
                if i + 1 < len(pattern.stops) and pattern.stops[i + 1] in self.stops:
                    next_stops[self.stops[pattern.stops[i + 1]].name] += 1
                    next_codes[pattern.stops[i + 1]] += 1
        if not heads:
            for pattern, _ in self.stop_patterns(code):
                heads[pattern.headsign] += 1
        return {
            "code": code,
            "name": stop.name,
            "lat": stop.lat,
            "lon": stop.lon,
            "district": stop.district,
            "smart": stop.smart,
            "towards": [name for name, _ in heads.most_common(3)],
            "official": stop.direction,  # IETT's own label for which way this stop's traffic goes
            "next": next_stops.most_common(1)[0][0] if next_stops else None,
            # Compass direction buses leave this stop in (towards the next stop), 0 = north.
            "bearing": bearing_deg(stop.lat, stop.lon, self.stops[next_codes.most_common(1)[0][0]].lat,
                                   self.stops[next_codes.most_common(1)[0][0]].lon) if next_codes else None,
            "lines": sorted(lines, key=line_sort_key),
        }

    def opposite(self, code):
        """The stop across the road: same name, close by, serving the other direction."""
        stop = self.stops[code]
        best = None
        for d, other in self.nearby(stop.lat, stop.lon, radius_m=250, limit=40):
            if other.code == code or other.folded != stop.folded:
                continue
            if best is None or d < best[0]:
                best = (d, other)
        return best[1].code if best else None

    # ---- search ---------------------------------------------------------------------

    def search(self, query, lat=None, lon=None, limit=8):
        q = fold(query).strip()
        if not q:
            return {"lines": [], "stops": []}
        tokens = q.split()

        lines = []
        for line in self.lines.values():
            code = fold(line["code"])
            if code == q:
                rank = 0
            elif code.startswith(q):
                rank = 1
            elif all(t in line["folded"] for t in tokens):
                rank = 2
            else:
                continue
            lines.append((rank, len(code), line["code"]))
        lines.sort()

        groups = {}
        for stop in self.stops.values():
            if stop.code not in self.by_stop:
                continue
            name = stop.folded
            if not all(t in name for t in tokens):
                continue
            rank = 0 if name.startswith(q) else 1
            dist = distance_m(lat, lon, stop.lat, stop.lon) if lat is not None else 0
            key = (name, stop.district)
            groups.setdefault(key, []).append((rank, dist, stop))
        stop_groups = sorted(groups.values(), key=lambda g: (min(x[0] for x in g), min(x[1] for x in g)))

        stops = []
        for group in stop_groups[:limit]:
            for _, dist, stop in sorted(group, key=lambda x: x[1])[:2]:
                summary = self.stop_summary(stop.code)
                summary["distanceM"] = int(dist) if lat is not None else None
                stops.append(summary)
        return {
            "lines": [self.line_card(code) for _, _, code in lines[:limit]],
            "stops": stops[: limit * 2],
        }

    def line_card(self, code):
        line = self.lines.get(code, {"code": code, "name": ""})
        return {"code": code, "name": line["name"]}


def line_sort_key(code):
    digits = "".join(ch for ch in code if ch.isdigit())
    return (int(digits) if digits else 10_000, code)
