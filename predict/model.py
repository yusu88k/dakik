"""First arrival-time model: how long each stop-to-stop segment has taken so far.

Collected positions are turned into the moments buses passed each stop. The time
between consecutive stops is stored per time-of-day band. A prediction adds up the
segments between a bus and the stop.
"""

import statistics
from collections import defaultdict
from datetime import datetime

from collector.iett import ISTANBUL

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_GAP_S = 300  # A longer silence starts a new piece of track.
NEW_TRIP_DROP_M = 300  # Jumping back this far means a new trip on the same route.
MAX_SEGMENT_S = 1800
MIN_SAMPLES = 3
DEFAULT_SPEED_MS = 18 / 3.6
TERMINAL_RADIUS_M = 150
LIVE_MIN_GAIN_M = 30


def to_epoch(seen_at):
    return datetime.strptime(seen_at, TIME_FORMAT).replace(tzinfo=ISTANBUL).timestamp()


def band_of(epoch):
    hour = datetime.fromtimestamp(epoch, ISTANBUL).hour
    if 6 <= hour < 10:
        return "sabah"
    if 10 <= hour < 16:
        return "gunduz"
    if 16 <= hour < 20:
        return "aksam"
    return "gece"


def load_tracks(conn, line, since=None, until=None):
    """Positions per vehicle, oldest first: kapino -> [(epoch, lat, lon, speed, route_code)]."""
    query = "SELECT kapino, seen_at, lat, lon, speed_kmh, route_code FROM positions WHERE line = ?"
    params = [line]
    if since:
        query += " AND seen_at >= ?"
        params.append(since)
    if until:
        query += " AND seen_at < ?"
        params.append(until)
    tracks = defaultdict(list)
    for kapino, seen_at, lat, lon, speed, route_code in conn.execute(query + " ORDER BY kapino, seen_at", params):
        tracks[kapino].append((to_epoch(seen_at), lat, lon, speed, route_code))
    return tracks


def progress_runs(route, track, min_points=2):
    """Split a track into runs of steady forward travel along `route`: [(epoch, along)].

    Standing still or GPS jitter backwards keeps the furthest distance reached, so time
    spent waiting is counted before the next stop, not spread over earlier ones.
    """
    runs = []
    current = prev = None
    for t, lat, lon, *_ in track:
        if prev is not None and t - prev[0] > MAX_GAP_S:
            current = prev = None
        along = route.locate(lat, lon, near=prev[1] if prev else None)
        if along is None:
            current = prev = None
            continue
        if prev is not None and along < prev[1] - NEW_TRIP_DROP_M:
            current = prev = None
        if current is None:
            current = []
            runs.append(current)
        if prev is not None:
            along = max(along, prev[1])
        current.append((t, along))
        prev = (t, along)
    return [run for run in runs if len(run) >= min_points]


def passages(route, run):
    """(stop index, epoch) for each stop the run passed, interpolated between positions."""
    result = []
    for (t0, a0), (t1, a1) in zip(run, run[1:]):
        if a1 <= a0:
            continue
        for i in route.stops_between(a0, a1):
            fraction = (route.stops[i].dist - a0) / (a1 - a0)
            result.append((i, t0 + fraction * (t1 - t0)))
    return result


def _quartiles(values):
    q1, q2, q3 = statistics.quantiles(values, n=4, method="inclusive")
    return (q1, q2, q3)


class SegmentModel:
    def __init__(self):
        self._samples_by_band = defaultdict(list)
        self._samples_all = defaultdict(list)
        self._distance = defaultdict(float)
        self._time = defaultdict(float)
        self._by_band = {}
        self._all = {}
        self._speed = {}
        self.sample_count = 0

    def add_runs(self, route, runs):
        key = (route.line, route.direction)
        for run in runs:
            passed = dict(passages(route, run))
            for i, t in passed.items():
                if i + 1 not in passed:
                    continue
                dt = passed[i + 1] - t
                if not 0 < dt <= MAX_SEGMENT_S:
                    continue
                self._samples_by_band[(*key, i, band_of(t))].append(dt)
                self._samples_all[(*key, i)].append(dt)
                self._distance[key] += route.segment_length(i)
                self._time[key] += dt
                self.sample_count += 1

    def finalize(self):
        self._by_band = {
            k: _quartiles(v) for k, v in self._samples_by_band.items() if len(v) >= MIN_SAMPLES
        }
        self._all = {k: _quartiles(v) for k, v in self._samples_all.items() if len(v) >= MIN_SAMPLES}
        self._speed = {k: self._distance[k] / self._time[k] for k in self._time if self._time[k] > 0}
        self._samples_by_band.clear()
        self._samples_all.clear()
        return self

    def is_learned(self, route):
        """True if this route's predictions come from measured segment times."""
        return getattr(route, "learnable", True) and (route.line, route.direction) in self._speed

    def segment_time(self, route, i, band):
        """(low, typical, high) seconds for segment i, from data or average speed.

        Routes marked `learnable = False` (city-wide variants whose stop order may differ
        from the study lists) never borrow another list's segment samples.
        """
        if getattr(route, "learnable", True):
            key = (route.line, route.direction, i)
            measured = self._by_band.get((*key, band)) or self._all.get(key)
            if measured:
                return measured
            speed = self._speed.get((route.line, route.direction))
            if speed:
                typical = route.segment_length(i) / speed
                return (typical * 0.75, typical, typical * 1.4)
        speed = getattr(route, "scheduled_speed", None) or DEFAULT_SPEED_MS
        typical = route.segment_length(i) / speed
        return (typical * 0.7, typical, typical * 1.5)

    def eta(self, route, along, target, band):
        """(low, typical, high) seconds from `along` to stop index `target`, or None if passed."""
        if route.stops[target].dist <= along:
            return None
        start = route.segment_at(along)
        length = route.segment_length(start)
        remaining = 1.0 if length == 0 else (route.stops[start + 1].dist - along) / length
        total = [part * remaining for part in self.segment_time(route, start, band)]
        for i in range(start + 1, target):
            for k, part in enumerate(self.segment_time(route, i, band)):
                total[k] += part
        return tuple(total)


def build_model(conn, routes, since=None, until=None):
    model = SegmentModel()
    for line in sorted({line for line, _ in routes}):
        tracks = load_tracks(conn, line, since, until)
        for (route_line, _), route in routes.items():
            if route_line != line:
                continue
            for track in tracks.values():
                # Every direction is tried: travel against a route never counts as progress,
                # so a stale direction label cannot produce wrong samples.
                model.add_runs(route, progress_runs(route, track))
    return model.finalize()


def direction_of(route_code):
    parts = (route_code or "").split("_")
    return parts[1] if len(parts) > 1 and parts[1] in ("G", "D") else None


def live_state(line_routes, track):
    """(route, along) for a live vehicle, or None if it is not on any of its routes.

    Prefers the direction the bus actually moved along in its recent positions, then
    the direction in its last known label.
    """
    label = direction_of(track[-1][4]) if track else None
    candidates = []
    for route in line_routes:
        runs = progress_runs(route, track, min_points=1)
        if not runs or runs[-1][-1][0] != track[-1][0]:
            continue  # The latest position is not on this route.
        run = runs[-1]
        candidates.append((run[-1][1] - run[0][1], route.direction == label, route, run[-1][1]))
    if not candidates:
        return None
    moving = [c for c in candidates if c[0] >= LIVE_MIN_GAIN_M]
    pool = moving or candidates
    best = max(pool, key=lambda c: (c[0], c[1]) if moving else (c[1], c[0]))
    return best[2], best[3]
