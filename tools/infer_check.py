"""Check whether a bus's line can be inferred from its movement along real road shapes.

python tools/infer_check.py

Fleet records carry every vehicle's position but not its line. If a vehicle's last two
fixes move forward along the road shape of exactly one line, that line is a candidate.
This script measures how often such guesses agree with lines known from the official
per-line requests. Only enable inference in the app if precision is at least 0.95 over
several hundred checked vehicles: a wrong line is a ghost bus.

First result (2026-11-09): with straight stop-to-stop chains, 5 of 10 guesses were wrong.
With real road shapes, 4 of 4 were right, which is too few samples to decide.
"""

import json
import math
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.network import Network, distance_m  # noqa: E402
from predict.model import to_epoch  # noqa: E402

CELL = 0.003
MAX_OFFSET_M = 30.0
MIN_MOVE_M = 80.0


def build_index(network_path, net):
    conn = sqlite3.connect(f"file:{Path(network_path).as_posix()}?mode=ro", uri=True)
    grid, cum, xy = defaultdict(list), {}, {}
    for route_code, coords in conn.execute("SELECT route_code, coords FROM shapes"):
        if route_code not in net.patterns:
            continue
        points = [(lat, lon) for lon, lat in json.loads(coords)]
        xy[route_code] = points
        lengths = [0.0]
        for a, b in zip(points, points[1:]):
            lengths.append(lengths[-1] + distance_m(*a, *b))
        cum[route_code] = lengths
        for i, (a, b) in enumerate(zip(points, points[1:])):
            for y in range(int(min(a[0], b[0]) // CELL), int(max(a[0], b[0]) // CELL) + 1):
                for x in range(int(min(a[1], b[1]) // CELL), int(max(a[1], b[1]) // CELL) + 1):
                    grid[(y, x)].append((route_code, i))
    conn.close()
    return grid, cum, xy


def matches(index, lat, lon):
    grid, cum, xy = index
    cy, cx = int(lat // CELL), int(lon // CELL)
    found = {}
    k = math.cos(math.radians(lat))
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for route_code, i in grid.get((cy + dy, cx + dx), ()):
                (alat, alon), (blat, blon) = xy[route_code][i], xy[route_code][i + 1]
                ax, ay, bx, by, px, py = alon * k, alat, blon * k, blat, lon * k, lat
                ddx, ddy = bx - ax, by - ay
                length_sq = ddx * ddx + ddy * ddy
                t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((px - ax) * ddx + (py - ay) * ddy) / length_sq))
                offset = math.hypot(px - (ax + t * ddx), py - (ay + t * ddy)) * 111_320
                if offset <= MAX_OFFSET_M:
                    along = cum[route_code][i] + t * (cum[route_code][i + 1] - cum[route_code][i])
                    if route_code not in found or offset < found[route_code][1]:
                        found[route_code] = (along, offset)
    return found


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    network_path = ROOT / "data" / "network.sqlite"
    net = Network(network_path)
    index = build_index(network_path, net)
    conn = sqlite3.connect(f"file:{(ROOT / 'data' / 'iett.sqlite').as_posix()}?mode=ro", uri=True)
    rows = conn.execute(
        "SELECT f.lat, f.lon, f.seen_at, f.prev_lat, f.prev_lon, f.prev_seen_at, a.line"
        " FROM fleet_latest f LEFT JOIN assignments a ON a.kapino = f.kapino"
        " WHERE f.prev_seen_at IS NOT NULL"
    ).fetchall()
    known = right = new = 0
    wrong = []
    for lat, lon, seen, plat, plon, pseen, truth in rows:
        if not 0 < to_epoch(seen) - to_epoch(pseen) <= 300 or distance_m(plat, plon, lat, lon) < MIN_MOVE_M:
            continue
        before, after = matches(index, plat, plon), matches(index, lat, lon)
        forward = [rc for rc in before.keys() & after.keys() if after[rc][0] > before[rc][0] + MIN_MOVE_M / 2]
        lines = {net.patterns[rc].line for rc in forward}
        if len(lines) != 1:
            continue
        line = lines.pop()
        if truth:
            known += 1
            right += line == truth
            if line != truth:
                wrong.append((truth, line))
        else:
            new += 1
    precision = right / known if known else None
    print(f"checked {known} vehicles with a known line: {right} right, precision {precision}")
    print(f"examples of wrong guesses: {wrong[:8]}")
    print(f"vehicles that would gain a line: {new}")
    print("Enable only if precision >= 0.95 over several hundred checks.")


if __name__ == "__main__":
    main()
