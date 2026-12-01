"""Line geometry from official stop lists: a GPS position becomes a distance along a route.

The route shape is the chain of straight lines between consecutive stops. Stops are a
few hundred metres apart, so this is close enough to the road for matching buses.
"""

import bisect
import math
from dataclasses import dataclass

LAT0 = 41.05
LON0 = 28.9
M_PER_DEG_LAT = 110_574.0
M_PER_DEG_LON = 111_320.0 * math.cos(math.radians(LAT0))

MAX_OFFSET_M = 250.0  # Farther than this from the route counts as off-route.
# With a previous position, search near it first, which keeps loops and parallel roads apart.
NEAR_BEHIND_M = 1_500.0
NEAR_AHEAD_M = 4_000.0
NEAR_PENALTY = 0.1  # Metres of offset charged per metre away from the previous position.


def to_xy(lat, lon):
    return ((lon - LON0) * M_PER_DEG_LON, (lat - LAT0) * M_PER_DEG_LAT)


@dataclass(frozen=True)
class Stop:
    seq: int
    code: str
    name: str
    lat: float
    lon: float
    dist: float  # Metres from the first stop along the route.


class Route:
    def __init__(self, line, direction, stops):
        """`stops`: (seq, code, name, lat, lon) tuples in travel order, at least two."""
        self.line = line
        self.direction = direction
        self._xy = [to_xy(s[3], s[4]) for s in stops]
        built = []
        dist = 0.0
        for i, (seq, code, name, lat, lon) in enumerate(stops):
            if i:
                dist += math.dist(self._xy[i - 1], self._xy[i])
            built.append(Stop(seq, code, name, lat, lon, dist))
        self.stops = built
        self.length = dist
        self._dists = [s.dist for s in built]

    def segment_at(self, along):
        """Index i of the segment from stop i to stop i+1 that contains `along`."""
        i = bisect.bisect_right(self._dists, along) - 1
        return max(0, min(i, len(self.stops) - 2))

    def segment_length(self, i):
        return self._dists[i + 1] - self._dists[i]

    def stops_between(self, start, end):
        """Indices of stops with start < dist <= end."""
        return range(bisect.bisect_right(self._dists, start), bisect.bisect_right(self._dists, end))

    def locate(self, lat, lon, near=None):
        """Distance along the route of the matching point, or None if off-route."""
        px, py = to_xy(lat, lon)
        if near is not None:
            first = self.segment_at(near - NEAR_BEHIND_M)
            last = self.segment_at(near + NEAR_AHEAD_M)
            found = self._best_match(px, py, range(first, last + 1), near)
            if found is not None:
                return found
        return self._best_match(px, py, range(len(self.stops) - 1), None)

    def _best_match(self, px, py, segments, near):
        best_score = best_along = None
        for i in segments:
            (ax, ay), (bx, by) = self._xy[i], self._xy[i + 1]
            dx, dy = bx - ax, by - ay
            length_sq = dx * dx + dy * dy
            t = 0.0
            if length_sq:
                t = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
            offset = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if offset > MAX_OFFSET_M:
                continue
            along = self._dists[i] + t * math.sqrt(length_sq)
            score = offset if near is None else offset + NEAR_PENALTY * abs(along - near)
            if best_score is None or score < best_score:
                best_score, best_along = score, along
        return best_along


def load_routes(conn, lines=None):
    """Routes from each line's latest stop snapshot, keyed by (line, direction)."""
    rows = conn.execute(
        "SELECT line, direction, seq, stop_code, stop_name, lat, lon FROM line_stops AS s"
        " WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM line_stops WHERE line = s.line)"
        " AND lat IS NOT NULL AND lon IS NOT NULL ORDER BY line, direction, seq"
    ).fetchall()
    grouped = {}
    for line, direction, seq, code, name, lat, lon in rows:
        if lines is None or line in lines:
            grouped.setdefault((line, direction), []).append((seq, code, name, lat, lon))
    return {
        key: Route(key[0], key[1], stops) for key, stops in grouped.items() if len(stops) >= 2
    }
