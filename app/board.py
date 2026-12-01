"""Departure boards, line views and direct-trip options built from live + planned data.

Honesty rules (from the design review):
- Live and planned never look alike: live arrivals carry seconds-to-arrival and data age;
  planned trips carry only a clock time.
- A planned trip is only listed after the last live bus of the same line and direction,
  so one real trip never appears twice (the "ghost bus" fix).
- A bus whose position is older than STALE_SECONDS is flagged; older than LOST_SECONDS
  it leaves the list.
"""

import math
import re
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from collector import iett
from collector.iett import ISTANBUL
from predict.model import (
    TERMINAL_RADIUS_M, SegmentModel, band_of, build_model, live_state, to_epoch,
)
from predict.routes import load_routes

from .network import WALK_M_PER_MIN, bearing_deg, distance_m, line_sort_key

STALE_SECONDS = 170       # Two missed updates.
LOST_SECONDS = 300
PASSED_MARGIN_M = 25
PLANNED_HORIZON = timedelta(hours=3)
PLANNED_AFTER_LIVE_S = 120
MODEL_REFRESH_SECONDS = 1800
SCHEDULE_RETRY_SECONDS = 600
ALERT_REFRESH_SECONDS = 1800
FLEET_INTERVAL_S = 65
DEMAND_MIN_GAP_S = 600
THIN_FRESH_S = 50 * 60     # the line's last İETT reading must be this recent
THIN_SHARE = 0.3           # at most this share of its usual bus count -> "thin service"
THIN_MIN_USUAL = 6


def thin_service(polls, now_epoch):
    """polls: [(epoch, vehicles)] of a line's successful İETT line readings, oldest first.
    {'now': n, 'usual': m} when the latest reading shows far fewer buses than usual at
    this time of day, else None."""
    if not polls:
        return None
    last_at, last_n = polls[-1]
    if now_epoch - last_at > THIN_FRESH_S:
        return None
    hour = datetime.fromtimestamp(now_epoch, ISTANBUL).hour
    usual = sorted(n for t, n in polls
                   if now_epoch - t > 90 * 60
                   and abs(datetime.fromtimestamp(t, ISTANBUL).hour - hour) <= 2)
    if len(usual) < 4:
        return None
    median = usual[len(usual) // 2]
    if median < THIN_MIN_USUAL or last_n > max(1, median * THIN_SHARE):
        return None
    return {"now": last_n, "usual": median}


def day_type(moment):
    weekday = moment.weekday()
    return "C" if weekday == 5 else "P" if weekday == 6 else "I"


class ModelCache:
    """Study-line routes and the learned model, rebuilt in the background."""

    def __init__(self, db_uri, study_lines):
        self._db_uri = db_uri
        self._lines = set(study_lines)
        self._lock = threading.Lock()
        self.state = None  # (routes by (line, dir), model)
        self.error = None

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="model").start()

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
                    self.state = (routes, model)
                self.error = None
            except Exception as exc:
                self.error = str(exc)
            time.sleep(MODEL_REFRESH_SECONDS)

    def get(self):
        with self._lock:
            return self.state


class ScheduleCache:
    """Planned departures per line, fetched on demand once a day and kept on disk."""

    def __init__(self, cache_path):
        self._path = cache_path
        self._lock = threading.Lock()
        self._memory = {}
        self._failed = {}
        conn = sqlite3.connect(self._path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schedules (line TEXT, fetched_on TEXT, rows TEXT,"
            " PRIMARY KEY (line, fetched_on))"
        )
        conn.commit()
        conn.close()

    def get(self, line, today):
        key = (line, today)
        if key in self._memory:
            return self._memory[key]
        with self._lock:
            if key in self._memory:
                return self._memory[key]
            conn = sqlite3.connect(self._path)
            try:
                row = conn.execute(
                    "SELECT rows FROM schedules WHERE line = ? AND fetched_on = ?", key
                ).fetchone()
                if row:
                    import json
                    cached = json.loads(row[0])
                    if not cached or len(cached[0]) >= 5:
                        self._memory[key] = cached
                        return cached
                if time.time() - self._failed.get(line, 0) < SCHEDULE_RETRY_SECONDS:
                    return []
                try:
                    raw = iett.fetch_schedule(line, timeout=15)
                except iett.ApiError:
                    self._failed[line] = time.time()
                    return []
                rows = [
                    [r.get("SGUZERAH") or "", r.get("SYON") or "", r.get("SGUNTIPI") or "", r.get("DT") or "",
                     (r.get("GUZERGAH_ISARETI") or "").strip()]
                    for r in raw if r.get("DT")
                ]
                import json
                conn.execute("INSERT OR REPLACE INTO schedules VALUES (?,?,?)", (line, today, json.dumps(rows)))
                conn.commit()
                self._memory[key] = rows
                return rows
            finally:
                conn.close()


def fix_mojibake(text):
    """'BogazkÃ¶y' -> 'Bogazköy': UTF-8 bytes that were read as Latin-1 somewhere upstream."""
    if not any(ch in text for ch in "ÃÄÅ"):
        return text
    for codec in ("latin-1", "cp1252"):
        try:
            return text.encode(codec).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return text


class AlertCache:
    """IETT service announcements, refreshed every half hour."""

    TIME_RE = re.compile(r"\b(\d{1,2})[:.](\d{2})\b")

    def __init__(self):
        self.by_line = {}
        self.updated_at = None

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="alerts").start()

    def _loop(self):
        method = "GetDuyurular_json"
        url = f"{iett.BASE}/UlasimDinamikVeri/Duyurular.asmx"
        while True:
            try:
                rows = iett.parse_json_result(iett._post(url, method, {}, 40), method)
                by_line = defaultdict(list)
                for row in rows:
                    text = fix_mojibake(" ".join((row.get("MESAJ") or "").split()))
                    if not text:
                        continue
                    cancelled = []
                    if (row.get("TIP") or "").lower() == "sefer" and "yapilamayacak" in fold_ascii(text):
                        cancelled = [f"{int(h):02d}:{m}" for h, m in self.TIME_RE.findall(text)]
                    by_line[(row.get("HATKODU") or "").strip()].append({
                        "kind": "cancel" if cancelled else "notice",
                        "text": sentence_case(text),
                        "cancelled": cancelled,
                        "recorded": (row.get("GUNCELLEME_SAATI") or "").replace("Kayit Saati:", "").strip(),
                    })
                self.by_line = dict(by_line)
                self.updated_at = time.time()
            except Exception:
                pass
            time.sleep(ALERT_REFRESH_SECONDS)

    def for_line(self, line):
        return self.by_line.get(line, [])


def fold_ascii(text):
    return text.lower().translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iissgguuoocc"))


def sentence_case(text):
    lowered = text.lower().replace("i̇", "i")
    return lowered[:1].upper() + lowered[1:]


SNAP_M = 60


def snap_to_shape(lat, lon, coords):
    """(lat, lon, bearing) of the nearest point on a [[lon, lat], ...] line within SNAP_M."""
    if not coords or len(coords) < 2:
        return None
    k = math.cos(math.radians(lat)) * 111_320
    m = 110_540
    best = None
    for (ax, ay), (bx, by) in zip(coords, coords[1:]):
        dx, dy = (bx - ax) * k, (by - ay) * m
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, ((lon - ax) * k * dx + (lat - ay) * m * dy) / length))
        px, py = ax + (bx - ax) * t, ay + (by - ay) * t
        d = math.hypot((lon - px) * k, (lat - py) * m)
        if best is None or d < best[0]:
            best = (d, py, px, round((math.degrees(math.atan2(dx, dy)) + 360) % 360))
    if best[0] > SNAP_M:
        return None
    return best[1], best[2], best[3]


GLIDE_SECONDS = 75     # a moving bus is drawn at most this far past its last real fix
GLIDE_MAX_M = 600


def moving_speed(track):
    """Average m/s between a bus's last two fixes (red lights and stops included), or None."""
    if len(track) < 2:
        return None
    (t0, a0, o0), (t1, a1, o1) = track[-2][:3], track[-1][:3]
    dt = t1 - t0
    if not 20 <= dt <= 200:
        return None
    v = distance_m(a0, o0, a1, o1) / dt
    return round(min(v, 15.0), 1) if v >= 1.0 else 0.0


def road_ahead(lat, lon, coords, heading, meters):
    """The road a bus will drive next: [[lon, lat], ...] from its snapped position, `meters`
    along the shape in the direction of its heading. [] when it is not on that road."""
    if not coords or len(coords) < 2 or heading is None or meters < 5:
        return []
    k = math.cos(math.radians(lat)) * 111_320
    m = 110_540
    best = None
    for i, ((ax, ay), (bx, by)) in enumerate(zip(coords, coords[1:])):
        dx, dy = (bx - ax) * k, (by - ay) * m
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, ((lon - ax) * k * dx + (lat - ay) * m * dy) / length))
        px, py = ax + (bx - ax) * t, ay + (by - ay) * t
        d = math.hypot((lon - px) * k, (lat - py) * m)
        if best is None or d < best[0]:
            best = (d, i, px, py, (math.degrees(math.atan2(dx, dy)) + 360) % 360)
    d, i, px, py, road = best
    if d > SNAP_M:
        return []
    forward = abs((road - heading + 180) % 360 - 180) < 90
    rest = coords[i + 1:] if forward else coords[i::-1]
    out, left, here = [[px, py]], meters, (px, py)
    for x, y in rest:
        step = math.hypot((x - here[0]) * k, (y - here[1]) * m)
        if step >= left:
            f = left / step if step else 0
            out.append([here[0] + (x - here[0]) * f, here[1] + (y - here[1]) * f])
            break
        out.append([x, y]); left -= step; here = (x, y)
    return [[round(x, 5), round(y, 5)] for x, y in out] if len(out) > 1 else []


def glide_of(lat, lon, coords, heading, speed, age):
    """(m/s, road ahead) for drawing a bus moving between real fixes, or (0, [])."""
    if not speed or age > 120:
        return 0, []
    ahead = road_ahead(lat, lon, coords, heading, min(GLIDE_MAX_M, speed * GLIDE_SECONDS))
    return (speed, ahead) if ahead else (0, [])


class Board:
    def __init__(self, network, models, schedules, alerts, db_uri, demand_uri, study_lines):
        self.net = network
        self.models = models
        self.schedules = schedules
        self.alerts = alerts
        self.db_uri = db_uri
        self.demand_uri = demand_uri
        self.study = set(study_lines)
        self._demand_sent = {}

    # ---- shared helpers -------------------------------------------------------------

    def line_alerts(self, line):
        """İETT's announcements for a line, led by our own warning when its buses vanished."""
        alerts = list(self.alerts.for_line(line)) if self.alerts else []
        thin = self._thin(line)
        if thin:
            alerts.insert(0, {
                "kind": "thin", "cancelled": [], "recorded": "",
                "text": (f"İETT'nin kendi sisteminde bu hatta şu an {thin['now']} otobüs görünüyor; bu saatlerde "
                         f"genelde {thin['usual']} civarı olur. Bazı otobüsler canlı konumu hatta bağlı "
                         "olmadan sefer yapıyor olabilir, bazı seferler de yapılmıyor olabilir: tarife saatleri "
                         "tutabilir ama garanti değil. Vaktin darsa başka bir hatta da bak."),
                "now": thin["now"], "usual": thin["usual"],
            })
        return alerts

    def _thin(self, line):
        cache = self.__dict__.setdefault("_thin_cache", {})
        hit = cache.get(line)
        now = time.time()
        if hit and now - hit[0] < 60:
            return hit[1]
        result = None
        try:
            since = datetime.fromtimestamp(now - 4 * 86400, timezone.utc).isoformat(timespec="seconds")
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT polled_at, vehicles FROM polls WHERE line = ? AND ok = 1 AND polled_at >= ? ORDER BY polled_at",
                    (line, since[:19]),
                ).fetchall()
            finally:
                conn.close()
            polls = [(datetime.fromisoformat(p).timestamp(), n) for p, n in rows]
            result = thin_service(polls, now)
        except (sqlite3.Error, ValueError):
            result = None
        cache[line] = (now, result)
        return result

    def _conn(self):
        return sqlite3.connect(self.db_uri, uri=True)

    def note_demand(self, lines):
        """Tell the collector these lines matter now, so it refreshes them sooner."""
        now = time.time()
        fresh = [l for l in lines if l not in self.study and now - self._demand_sent.get(l, 0) > DEMAND_MIN_GAP_S]
        if not fresh:
            return
        try:
            conn = sqlite3.connect(self.demand_uri, timeout=2)
            with conn:
                conn.executemany("INSERT OR REPLACE INTO demand VALUES (?,?)", [(l, now) for l in fresh])
            conn.close()
            for line in fresh:
                self._demand_sent[line] = now
        except sqlite3.Error:
            pass

    def refresh_in(self, conn):
        row = conn.execute("SELECT MAX(polled_at) FROM polls WHERE line = 'FLEET' AND ok = 1").fetchone()
        if not row or not row[0]:
            return 30
        last = datetime.fromisoformat(row[0]).timestamp()
        wait = last + FLEET_INTERVAL_S + 6 - time.time()
        return int(min(70, max(8, wait)))

    def _routes_for_line(self, line):
        """(routes, learned?) used to place a live bus of this line."""
        state = self.models.get()
        if state and line in self.study:
            routes, model = state
            study_routes = [r for (l, _), r in routes.items() if l == line]
            if study_routes:
                return study_routes, model
        return self.net.main_routes(line), state[1] if state else None

    def _live_vehicles(self, conn, lines, now_epoch):
        """kapino -> (line, track, speed, age) for fresh vehicles of these lines."""
        if not lines:
            return {}
        marks = ",".join("?" * len(lines))
        since = datetime.fromtimestamp(now_epoch - LOST_SECONDS, ISTANBUL).strftime("%Y-%m-%d %H:%M:%S")
        rows = conn.execute(
            "SELECT kapino, line, route_code, lat, lon, speed_kmh, seen_at, prev_lat, prev_lon, prev_seen_at"
            f" FROM vehicle_latest WHERE line IN ({marks}) AND seen_at >= ?",
            (*lines, since),
        ).fetchall()
        result = {}
        for kapino, line, rc, lat, lon, speed, seen_at, plat, plon, pseen in rows:
            t = to_epoch(seen_at)
            track = []
            if pseen and plat is not None:
                pt = to_epoch(pseen)
                if 0 < t - pt <= LOST_SECONDS:
                    track.append((pt, plat, plon, None, rc))
            track.append((t, lat, lon, speed, rc))
            result[kapino] = (line, rc, track, speed, max(0, int(now_epoch - t)))
        return result

    def headsign(self, line, route):
        """Where a route goes, named the same way as the timetable rows of that direction."""
        code = getattr(route, "route_code", None)
        if code in self.net.patterns:
            return self.net.patterns[code].headsign
        for rc in self.net.by_line.get(line, []):
            pattern = self.net.patterns[rc]
            if pattern.is_main and pattern.direction == route.direction:
                return pattern.headsign
        return route.stops[-1].name

    def _place(self, line, rc, track):
        """(route, along, model) for a live bus, trying the line's routes and its own variant."""
        routes, model = self._routes_for_line(line)
        candidates = list(routes)
        if rc in self.net.patterns and not any(getattr(r, "route_code", None) == rc for r in candidates):
            if rc.split("_")[-1] != "D0" or line not in self.study:
                candidates.append(self.net.route(rc))
        state = live_state(candidates, track)
        if state is None:
            return None
        return state[0], state[1], model

    # ---- stop board -----------------------------------------------------------------

    def stop_board(self, code, now=None):
        net = self.net
        if code not in net.stops:
            return None
        now = now or datetime.now(ISTANBUL)
        now_epoch = now.timestamp()
        band = band_of(now_epoch)
        summary = net.stop_summary(code)
        lines = summary["lines"]
        self.note_demand(lines)

        conn = self._conn()
        try:
            vehicles = self._live_vehicles(conn, lines, now_epoch)
            refresh_in = self.refresh_in(conn)
        finally:
            conn.close()

        groups = {}  # (line, headsign) -> dict

        def group(line, headsign):
            key = (line, headsign)
            if key not in groups:
                groups[key] = {"line": line, "towards": headsign, "live": [], "planned": [],
                               "alerts": self.line_alerts(line)}
            return groups[key]

        for pattern, _ in net.stop_patterns(code):
            if pattern.is_main:
                group(pattern.line, pattern.headsign)

        live_lines = set()
        for kapino, (line, rc, track, speed, age) in vehicles.items():
            live_lines.add(line)
            placed = self._place(line, rc, track)
            if placed is None:
                continue
            route, along, model = placed
            target = next(
                (i for i, s in enumerate(route.stops) if s.code == code and s.dist > along + PASSED_MARGIN_M),
                None,
            )
            if target is None or model is None and not getattr(route, "scheduled_speed", None):
                continue
            use_model = model or SegmentModel().finalize()
            low, typical, high = use_model.eta(route, along, target, band)
            if high - age < -90:
                continue  # Well past even the latest estimate: it has gone by.
            at_terminal = along < TERMINAL_RADIUS_M and (speed is None or speed < 3)
            g = group(line, self.headsign(line, route))
            g["live"].append({
                "kapino": kapino,
                "eta": int(max(0, typical - age)),
                "low": int(max(0, low - age)),
                "high": int(max(0, high - age)),
                "age": age,
                "stale": age > STALE_SECONDS,
                "stopsAway": target - route.segment_at(along),
                "distanceM": int(route.stops[target].dist - along),
                "atTerminal": at_terminal,
                "learned": use_model.is_learned(route),
            })

        today = now.strftime("%Y-%m-%d")
        dtype = day_type(now)
        for line in lines:
            cancelled = {t for a in self.alerts.for_line(line) for t in a["cancelled"]}
            for row in self.schedules.get(line, today):
                rc, direction, row_day, departs = row[:4]
                if row_day != dtype:
                    continue
                planned = self._planned_time(rc, line, direction, code, now, departs)
                if planned is None:
                    continue
                stop_time, headsign, at_origin = planned
                if not (now - timedelta(minutes=1) <= stop_time <= now + PLANNED_HORIZON):
                    continue
                g = group(line, headsign)
                g["planned"].append({
                    "time": stop_time.strftime("%H:%M"),
                    "departs": departs,
                    "atOrigin": at_origin,
                    "epoch": int(stop_time.timestamp()),
                    "cancelled": departs in cancelled,
                })

        rows = []
        for g in groups.values():
            g["planned"].sort(key=lambda p: p["epoch"])
            # A bus waiting at the terminal leaves at its timetable time, not "now": tie it to
            # the next planned departure and drop that trip from the timetable list, so one
            # trip is never shown twice.
            for a in g["live"]:
                if not a["atTerminal"]:
                    continue
                trip = next((p for p in g["planned"]
                             if not p["cancelled"] and self._clock_epoch(p["departs"], now) >= now_epoch - 120), None)
                if trip is None:
                    continue
                a["eta"] = int(max(0, trip["epoch"] - now_epoch))
                a["low"] = max(0, a["eta"] - 60)
                a["high"] = a["eta"] + 240
                a["departs"] = trip["departs"]
                g["planned"].remove(trip)
            g["live"].sort(key=lambda a: a["eta"])
            last_live = max((now_epoch + a["high"] for a in g["live"] if not a["stale"]), default=None)
            if last_live is not None:
                g["planned"] = [p for p in g["planned"] if p["epoch"] > last_live + PLANNED_AFTER_LIVE_S]
            g["planned"] = g["planned"][:3]
            g["live"] = g["live"][:3]
            g["coverage"] = "live" if g["line"] in live_lines else "planned"
            g["lineName"] = net.lines.get(g["line"], {}).get("name", "")
            rows.append(g)
        rows.sort(key=lambda g: (
            g["live"][0]["eta"] if g["live"] else 10_000 + (g["planned"][0]["epoch"] - now_epoch if g["planned"] else 50_000),
            line_sort_key(g["line"]),
        ))

        opposite = net.opposite(code)
        return {
            "stop": summary,
            "opposite": net.stop_summary(opposite) if opposite else None,
            "rows": rows,
            "coverage": {"live": len({r["line"] for r in rows if r["coverage"] == "live"}), "total": len(lines)},
            "generatedAt": int(now_epoch),
            "refreshIn": refresh_in,
        }

    @staticmethod
    def _clock_epoch(clock, now):
        """Epoch of today's "HH:MM" (tonight's after-midnight times count as tomorrow)."""
        try:
            hour, minute = (int(x) for x in clock.split(":")[:2])
        except ValueError:
            return 0
        moment = now.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
        if hour < 4 and now.hour >= 12:
            moment += timedelta(days=1)
        return moment.timestamp()

    def _planned_time(self, rc, line, direction, code, now, departs):
        """(time at this stop, headsign, is origin) for a planned departure, or None."""
        pattern = self.net.patterns.get(rc)
        if pattern is None:
            mains = [p for p in (self.net.patterns[c] for c in self.net.by_line.get(line, []))
                     if p.is_main and p.direction == direction]
            pattern = mains[0] if mains else None
        if pattern is None or code not in pattern.stops:
            return None
        try:
            hour, minute = (int(x) for x in departs.split(":")[:2])
        except ValueError:
            return None
        start = now.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
        if hour < 4 and now.hour >= 12:
            start += timedelta(days=1)  # After-midnight trips of tonight.
        index = pattern.stops.index(code)
        if index == 0:
            return start, pattern.headsign, True
        route = self.net.route(pattern.route_code)
        stop_index = next((i for i, s in enumerate(route.stops) if s.code == code), None)
        if stop_index is None or not route.length:
            return None
        duration = pattern.duration_s or (route.length / 5.0)
        offset = duration * route.stops[stop_index].dist / route.length
        return start + timedelta(seconds=offset), pattern.headsign, False

    # ---- nearby ---------------------------------------------------------------------

    def nearby(self, lat, lon, limit=8):
        cards = []
        for dist, stop in self.net.nearby(lat, lon, radius_m=700, limit=limit):
            board = self.stop_board(stop.code)
            if board is None:
                continue
            board["distanceM"] = int(dist)
            board["walkMin"] = max(1, round(dist / WALK_M_PER_MIN))
            cards.append(board)
        return cards

    # ---- line view ------------------------------------------------------------------

    def line_view(self, line, route_code=None, now=None):
        """A line's main routes, or one chosen variant (route_code) with its own stops,
        road, buses and timetable. `variants` lists every route of the line for picking."""
        net = self.net
        if line not in net.by_line:
            return None
        now = now or datetime.now(ISTANBUL)
        now_epoch = now.timestamp()
        self.note_demand([line])
        if route_code not in net.by_line[line]:
            route_code = None
        dtype = day_type(now)
        schedule = self.schedules.get(line, now.strftime("%Y-%m-%d"))
        trips = defaultdict(int)
        markers = {}
        for row in schedule:
            rc, _, row_day = row[:3]
            if len(row) > 4 and row[4]:
                markers[rc] = row[4]
            if row_day == dtype:
                trips[rc] += 1
        variants = sorted(
            ({"routeCode": rc, "direction": p.direction, "isMain": p.is_main, "origin": p.origin,
              "towards": p.headsign, "stops": len(p.stops), "tripsToday": trips.get(rc, 0),
              "marker": markers.get(rc, "")}
             for rc in net.by_line[line] for p in [net.patterns[rc]]),
            key=lambda v: (not v["isMain"], -v["tripsToday"], v["direction"]),
        )
        directions = []
        chosen = [net.route(route_code)] if route_code else net.main_routes(line)
        for route in chosen:
            pattern = net.patterns[route.route_code]
            directions.append({
                "routeCode": route.route_code,
                "direction": pattern.direction,
                "origin": pattern.origin,
                "towards": pattern.headsign,
                "stops": [{"code": s.code, "name": s.name, "lat": s.lat, "lon": s.lon} for s in route.stops],
                "shape": net.shape(route.route_code),
            })
        directions.sort(key=lambda d: d["direction"])

        conn = self._conn()
        try:
            vehicles = self._live_vehicles(conn, [line], now_epoch)
            refresh_in = self.refresh_in(conn)
        finally:
            conn.close()

        buses = []
        for kapino, (_, rc, track, speed, age) in vehicles.items():
            placed = self._place(line, rc, track)
            entry = {"kapino": kapino, "lat": track[-1][1], "lon": track[-1][2], "age": age,
                     "stale": age > STALE_SECONDS, "speed": speed, "heading": None,
                     "direction": None, "position": None}
            if len(track) > 1:
                entry["heading"] = bearing_deg(track[-2][1], track[-2][2], track[-1][1], track[-1][2])
            if route_code:
                # A chosen variant: place the bus on that variant's own stop list, if it is on it.
                variant_route = net.route(route_code)
                located = variant_route.locate(track[-1][1], track[-1][2], near=None)
                if located is not None and (rc == route_code or placed and placed[0].direction == variant_route.direction):
                    seg = variant_route.segment_at(located)
                    length = variant_route.segment_length(seg) or 1.0
                    entry["position"] = round(seg + (located - variant_route.stops[seg].dist) / length, 2)
                    entry["direction"] = variant_route.direction
            elif placed:
                route, along, _ = placed
                # Map the position onto the main stop list of that direction for the timeline.
                main = next((d for d in directions if d["direction"] == route.direction), None)
                if main:
                    main_route = net.route(main["routeCode"])
                    located = main_route.locate(track[-1][1], track[-1][2], near=None)
                    if located is not None:
                        seg = main_route.segment_at(located)
                        length = main_route.segment_length(seg) or 1.0
                        entry["position"] = round(seg + (located - main_route.stops[seg].dist) / length, 2)
                        entry["direction"] = route.direction
            road = next((d for d in directions if d["direction"] == entry["direction"]), None)
            entry["pace"], entry["ahead"] = glide_of(
                track[-1][1], track[-1][2], road["shape"] if road else [], entry["heading"], moving_speed(track), age)
            buses.append(entry)

        timetable = defaultdict(list)
        for row in schedule:
            rc, direction, row_day, departs = row[:4]
            if row_day == dtype and (route_code is None or rc == route_code):
                timetable[direction].append(departs)
        cancelled = {t for a in self.alerts.for_line(line) for t in a["cancelled"]}

        return {
            "line": line,
            "name": net.lines.get(line, {}).get("name", ""),
            "directions": directions,
            "variants": variants,
            "routeCode": route_code,
            "buses": buses,
            "timetable": {d: sorted(set(times)) for d, times in timetable.items()},
            "cancelled": sorted(cancelled),
            "alerts": self.line_alerts(line),
            "coverage": "live" if vehicles else "planned",
            "generatedAt": int(now_epoch),
            "refreshIn": refresh_in,
        }

    # ---- coverage -----------------------------------------------------------------

    def coverage(self):
        """Lines with live buses in the last 15 minutes, busiest first."""
        since = datetime.fromtimestamp(time.time() - 900, ISTANBUL).strftime("%Y-%m-%d %H:%M:%S")
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT line, COUNT(*) FROM vehicle_latest WHERE seen_at >= ? GROUP BY line ORDER BY COUNT(*) DESC",
                (since,),
            ).fetchall()
        finally:
            conn.close()
        return {
            "lines": [{"code": line, "name": self.net.lines.get(line, {}).get("name", ""), "buses": n} for line, n in rows],
            "totalLines": len(self.net.by_line),
        }

    # ---- vehicles on the map -------------------------------------------------------

    def _shape(self, route_code, line):
        """Road geometry for a vehicle's route (its own variant, else the line's main one), cached."""
        cache = self.__dict__.setdefault("_shape_cache", {})
        key = route_code or line
        if key not in cache:
            code = route_code
            if not code:
                mains = [rc for rc in self.net.by_line.get(line, []) if self.net.patterns[rc].is_main]
                code = mains[0] if mains else None
            cache[key] = self.net.shape(code) if code else []
        return cache[key]

    def vehicles_in(self, west, south, east, north, limit=400):
        now_epoch = time.time()
        since = datetime.fromtimestamp(now_epoch - STALE_SECONDS, ISTANBUL).strftime("%Y-%m-%d %H:%M:%S")
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT kapino, line, lat, lon, seen_at, prev_lat, prev_lon, route_code, prev_seen_at FROM vehicle_latest"
                " WHERE seen_at >= ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? LIMIT ?",
                (since, south, north, west, east, limit),
            ).fetchall()
        finally:
            conn.close()
        out = []
        for kapino, line, lat, lon, seen_at, plat, plon, route_code, pseen in rows:
            # A vehicle listed for a line but away from that line's route (going to the
            # garage, or reassigned) is not shown: labelling it "MK15" would be a ghost bus.
            routes = self.net.main_routes(line)
            if routes and not any(r.locate(lat, lon) is not None for r in routes):
                variant = self.net.patterns.get(route_code)
                if not variant or self.net.route(route_code).locate(lat, lon) is None:
                    continue
            heading = None
            if plat is not None and distance_m(plat, plon, lat, lon) > 15:
                heading = bearing_deg(plat, plon, lat, lon)
            pattern = self.net.patterns.get(route_code)
            towards = pattern.headsign if pattern else ""
            # GPS drifts 10-40 m; a bus close to its own road is drawn on the road.
            shape = self._shape(route_code if pattern else None, line)
            age = int(now_epoch - to_epoch(seen_at))
            speed = None
            if pseen and plat is not None:
                speed = moving_speed([(to_epoch(pseen), plat, plon), (to_epoch(seen_at), lat, lon)])
            pace, ahead = glide_of(lat, lon, shape, heading, speed, age)
            snapped = snap_to_shape(lat, lon, shape)
            if snapped:
                lat, lon, road_bearing = snapped
                if heading is not None:
                    heading = road_bearing if abs((road_bearing - heading + 180) % 360 - 180) < 90 else (road_bearing + 180) % 360
            out.append([kapino, line, round(lat, 5), round(lon, 5), age, heading, towards, pace, ahead])
        return out

    # ---- direct trips ---------------------------------------------------------------

    def plan(self, from_lat, from_lon, to_lat, to_lon, now=None):
        """Direct (no transfer) options from near A to near B, best first."""
        net = self.net
        now = now or datetime.now(ISTANBUL)
        band = band_of(now.timestamp())
        origins = net.nearby(from_lat, from_lon, radius_m=800, limit=25)
        targets = {stop.code: d for d, stop in net.nearby(to_lat, to_lon, radius_m=800, limit=25)}
        straight = distance_m(from_lat, from_lon, to_lat, to_lon)
        if straight < 500:
            return {"options": [], "walkOnly": True, "walkMin": max(1, round(straight / WALK_M_PER_MIN))}

        model = (self.models.get() or (None, None))[1] or SegmentModel().finalize()
        best = {}
        for walk_in, stop in origins:
            for pattern, i in net.stop_patterns(stop.code):
                exits = [(targets[c], j, c) for j, c in enumerate(pattern.stops) if j > i and c in targets]
                if not exits:
                    continue
                walk_out, j, exit_code = min(exits, key=lambda e: e[0] + (e[1] - i) * 60)
                route = net.route(pattern.route_code)
                si = next((k for k, s in enumerate(route.stops) if s.code == stop.code), None)
                sj = next((k for k, s in enumerate(route.stops) if s.code == exit_code and k > (si or 0)), None)
                if si is None or sj is None:
                    continue
                ride = model.eta(route, route.stops[si].dist + 0.5, sj, band)[1]
                walk_in_min = walk_in / WALK_M_PER_MIN
                walk_out_min = walk_out / WALK_M_PER_MIN
                score = walk_in_min * 1.5 + ride / 60 + walk_out_min * 1.5
                key = (pattern.line, pattern.headsign)
                if key not in best or score < best[key]["score"]:
                    best[key] = {
                        "score": score, "line": pattern.line, "towards": pattern.headsign,
                        "board": net.stop_summary(stop.code), "boardWalkM": int(walk_in),
                        "alight": net.stop_summary(exit_code), "alightWalkM": int(walk_out),
                        "rideStops": sj - si, "rideMin": max(1, round(ride / 60)),
                    }

        options = sorted(best.values(), key=lambda o: o["score"])[:6]
        for option in options:
            board = self.stop_board(option["board"]["code"], now)
            row = next((r for r in board["rows"] if r["line"] == option["line"] and r["towards"] == option["towards"]), None) if board else None
            walk_s = option["boardWalkM"] / WALK_M_PER_MIN * 60
            option["next"] = None
            if row:
                catchable = [a for a in row["live"] if a["high"] >= walk_s and not a["stale"]]
                if catchable:
                    option["next"] = {"kind": "live", **catchable[0]}
                elif row["planned"]:
                    later = [p for p in row["planned"] if p["epoch"] >= now.timestamp() + walk_s and not p["cancelled"]]
                    if later:
                        option["next"] = {"kind": "planned", **later[0]}
                option["coverage"] = row["coverage"]
            wait = 0
            if option["next"]:
                start = option["next"]["eta"] if option["next"]["kind"] == "live" else option["next"]["epoch"] - now.timestamp()
                wait = max(0, start - walk_s) / 60
            option["totalMin"] = round(option["boardWalkM"] / WALK_M_PER_MIN + wait + option["rideMin"]
                                       + option["alightWalkM"] / WALK_M_PER_MIN)
            arrive = now + timedelta(minutes=option["totalMin"])
            option["arriveAt"] = arrive.strftime("%H:%M")
            option.pop("score", None)
        options.sort(key=lambda o: o["totalMin"])
        return {"options": options, "walkOnly": False}
