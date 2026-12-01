"""Build the Istanbul-wide static network: stops, lines, stop sequences and road shapes.

python -m network.build

Sources (all official IETT open data):
- Stops with clean coordinates and direction labels: GetDurak_json (one request).
- Line names and durations: GetHat_json (one request).
- Stop order of every route variant: GTFS stop_times/trips/routes/stops files.
  The GTFS stop coordinates are corrupted, so only its stop codes are used.
- Road geometry of every route variant: the route GeoJSON (about 250 MB, streamed).

Run it again when the GTFS or GeoJSON files are updated.
"""

import argparse
import csv
import io
import json
import math
import sqlite3
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from collector import iett

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
DEFAULT_OUT = ROOT / "data" / "network.sqlite"
SIMPLIFY_TOLERANCE_M = 6.0

SCHEMA = """
CREATE TABLE stops (
    code      TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    lat       REAL NOT NULL,
    lon       REAL NOT NULL,
    direction TEXT NOT NULL,   -- official label of where the stop's traffic heads
    district  TEXT NOT NULL,
    smart     INTEGER NOT NULL -- has a live arrival display
);
CREATE TABLE lines (
    code         TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    length_km    REAL,
    trip_minutes REAL
);
CREATE TABLE patterns (
    route_code TEXT PRIMARY KEY, -- e.g. 146T_D_D0
    line       TEXT NOT NULL,
    direction  TEXT NOT NULL,    -- G or D
    is_main    INTEGER NOT NULL, -- the regular variant (suffix _D0)
    headsign   TEXT NOT NULL,    -- where the bus is going
    origin     TEXT NOT NULL,
    length_m   REAL,
    duration_s REAL,
    ring       INTEGER NOT NULL,
    stop_count INTEGER NOT NULL
);
CREATE TABLE pattern_stops (
    route_code TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    stop_code  TEXT NOT NULL,
    PRIMARY KEY (route_code, seq)
) WITHOUT ROWID;
CREATE INDEX idx_pattern_stops_stop ON pattern_stops (stop_code);
CREATE TABLE shapes (
    route_code TEXT PRIMARY KEY,
    coords     TEXT NOT NULL      -- JSON [[lon, lat], ...], simplified
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def log(message):
    print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)


def fix_mojibake(text):
    """routes.csv is UTF-8 that was decoded as cp1252 and saved again."""
    try:
        return text.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def read_semicolon_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        yield from csv.DictReader(file, delimiter=";")


def gtfs_patterns(gtfs_dir):
    """route_code -> (line, direction_id, headsign, [stop codes]) using each route's most common trip."""
    stop_code_by_id = {}
    for row in read_semicolon_csv(gtfs_dir / "stops.csv"):
        code = (row.get("stop_code") or "").strip()
        if code.isdigit():
            stop_code_by_id[row["stop_id"].strip()] = code

    routes = {}
    for row in read_semicolon_csv(gtfs_dir / "routes.csv"):
        route_code = (row.get("route_code") or "").strip()
        if route_code:
            routes[row["route_id"].strip()] = (route_code, fix_mojibake(row["route_short_name"].strip()))

    trips = {}
    for row in read_semicolon_csv(gtfs_dir / "trips.csv"):
        trips[row["trip_id"].strip()] = (row["route_id"].strip(), row["trip_headsign"].strip())
    log(f"GTFS: {len(stop_code_by_id):,} stops, {len(routes):,} routes, {len(trips):,} trips")

    counts = defaultdict(Counter)
    headsigns = defaultdict(Counter)

    def finish(trip_id, stops):
        if not stops or trip_id not in trips:
            return
        route_id, headsign = trips[trip_id]
        ordered = tuple(code for _, code in sorted(stops))
        counts[route_id][ordered] += 1
        headsigns[route_id][headsign] += 1

    with zipfile.ZipFile(gtfs_dir / "stop_times.zip") as archive:
        member = archive.infolist()[0].filename
        with archive.open(member) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
            next(reader)
            current, stops = None, []
            for trip_id, stop_id, seq, *_ in reader:
                if trip_id != current:
                    finish(current, stops)
                    current, stops = trip_id, []
                code = stop_code_by_id.get(stop_id)
                if code and seq.isdigit():
                    stops.append((int(seq), code))
            finish(current, stops)

    patterns = {}
    for route_id, counter in counts.items():
        if route_id not in routes:
            continue
        route_code, line = routes[route_id]
        stops = list(counter.most_common(1)[0][0])
        headsign = headsigns[route_id].most_common(1)[0][0]
        patterns[route_code] = (line, headsign, stops)
    log(f"GTFS: {len(patterns):,} route variants with stop order")
    return patterns


def _perpendicular_m(p, a, b, cos_lat):
    ax, ay = a[0] * cos_lat, a[1]
    bx, by = b[0] * cos_lat, b[1]
    px, py = p[0] * cos_lat, p[1]
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - ax, py - ay) * 111_320
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)) * 111_320


def simplify(coords, tolerance_m=SIMPLIFY_TOLERANCE_M):
    """Douglas-Peucker without recursion; keeps the line within tolerance of the original."""
    if len(coords) < 3:
        return coords
    cos_lat = math.cos(math.radians(coords[0][1]))
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]
    while stack:
        start, end = stack.pop()
        worst, worst_i = 0.0, None
        for i in range(start + 1, end):
            d = _perpendicular_m(coords[i], coords[start], coords[end], cos_lat)
            if d > worst:
                worst, worst_i = d, i
        if worst_i is not None and worst > tolerance_m:
            keep[worst_i] = True
            stack.append((start, worst_i))
            stack.append((worst_i, end))
    return [c for c, k in zip(coords, keep) if k]


def _number(text):
    try:
        return float(str(text).replace(",", "."))
    except (TypeError, ValueError):
        return None


def stream_shapes(path):
    """Yield (properties, coords) per feature; the file has one feature per line."""
    with open(path, encoding="utf-8") as file:
        for raw in file:
            raw = raw.strip()
            if not raw.startswith('{ "type": "Feature"'):
                continue
            feature = json.loads(raw.rstrip(","))
            geometry = feature.get("geometry") or {}
            coords = geometry.get("coordinates") or []
            if geometry.get("type") == "MultiLineString":
                coords = [point for part in coords for point in part]
            if len(coords) >= 2:
                yield feature["properties"], coords


def fetch_official_stops():
    method = "GetDurak_json"
    body = iett._post(iett.MAIN_DATA_URL, method, {"DurakKodu": ""}, timeout=120)
    return iett.parse_json_result(body, method)


def parse_point(text):
    # "POINT (28.69 41.00)"
    try:
        lon, lat = text.strip()[text.index("(") + 1:text.index(")")].split()
        return float(lat), float(lon)
    except (AttributeError, ValueError):
        return None


def build(out_path, gtfs_dir, geojson_path):
    tmp_path = out_path.with_suffix(".tmp")
    tmp_path.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp_path)
    conn.executescript(SCHEMA)

    log("Fetching official stops")
    stop_rows = []
    for raw in fetch_official_stops():
        point = parse_point(raw.get("KOORDINAT") or "")
        if point is None:
            continue
        stop_rows.append((
            str(raw["SDURAKKODU"]), (raw.get("SDURAKADI") or "").strip(), point[0], point[1],
            (raw.get("SYON") or "").strip(), (raw.get("ILCEADI") or "").strip(),
            int((raw.get("AKILLI") or "").upper() not in ("", "YOK")),
        ))
    conn.executemany("INSERT OR REPLACE INTO stops VALUES (?,?,?,?,?,?,?)", stop_rows)
    known_stops = {row[0] for row in stop_rows}
    log(f"Stops: {len(stop_rows):,}")

    log("Fetching line list")
    line_rows = [
        (raw["SHATKODU"], (raw.get("SHATADI") or "").strip(),
         _number(raw.get("HAT_UZUNLUGU")), _number(raw.get("SEFER_SURESI")))
        for raw in iett.fetch_lines(timeout=120)
    ]
    conn.executemany("INSERT OR REPLACE INTO lines VALUES (?,?,?,?)", line_rows)
    log(f"Lines: {len(line_rows):,}")

    patterns = gtfs_patterns(gtfs_dir)

    log("Reading road shapes (large file)")
    shape_info = {}
    shape_rows = []
    for props, coords in stream_shapes(geojson_path):
        route_code = (props.get("GUZERGAH_KODU") or "").strip()
        if not route_code or route_code in shape_info:
            continue
        simplified = [[round(lon, 5), round(lat, 5)] for lon, lat in simplify(coords)]
        shape_rows.append((route_code, json.dumps(simplified, separators=(",", ":"))))
        shape_info[route_code] = props
    conn.executemany("INSERT INTO shapes VALUES (?,?)", shape_rows)
    log(f"Shapes: {len(shape_rows):,}")

    stop_names = {row[0]: row[1] for row in stop_rows}
    pattern_rows, stop_seq_rows, missing_stops = [], [], 0
    for route_code, (line, _, stops) in patterns.items():
        parts = route_code.split("_")
        direction = parts[1] if len(parts) > 2 and parts[1] in ("G", "D") else "?"
        props = shape_info.get(route_code, {})
        kept = [code for code in stops if code in known_stops]
        missing_stops += len(stops) - len(kept)
        if len(kept) < 2:
            continue
        # The shape file's start/end names describe the line, not this direction,
        # so a variant's own first and last stops say where it starts and goes.
        pattern_rows.append((
            route_code, line, direction, int(route_code.endswith("_D0")),
            stop_names[kept[-1]], stop_names[kept[0]],
            _number(props.get("UZUNLUK")), _number(props.get("SURE")),
            int(str(props.get("RING_MI", "0")) == "1"), len(kept),
        ))
        stop_seq_rows.extend((route_code, i + 1, code) for i, code in enumerate(kept))
    conn.executemany("INSERT INTO patterns VALUES (?,?,?,?,?,?,?,?,?,?)", pattern_rows)
    conn.executemany("INSERT INTO pattern_stops VALUES (?,?,?)", stop_seq_rows)
    log(f"Patterns: {len(pattern_rows):,} ({missing_stops:,} stop references without coordinates dropped)")

    conn.execute("INSERT INTO meta VALUES ('built_at', ?)", (time.strftime("%Y-%m-%d %H:%M:%S"),))
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    tmp_path.replace(out_path)
    log(f"Wrote {out_path} ({out_path.stat().st_size / 1e6:.1f} MB)")


def main():
    parser = argparse.ArgumentParser(description="Build the static Istanbul network database.")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--gtfs", default=str(RAW / "gtfs"))
    parser.add_argument("--geojson", default=str(RAW / "routes_geojson" / "routes.geojson"))
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    build(Path(args.out), Path(args.gtfs), Path(args.geojson))


if __name__ == "__main__":
    main()
