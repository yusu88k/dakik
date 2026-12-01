"""Public accuracy report: how close our predictions were to when buses really arrived.

The model is trained on data before the last 24 hours, then asked to predict the last
24 hours. Truth is the moment each bus passed each stop, taken from its GPS track.
"""

import sqlite3
import statistics
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

from collector.iett import ISTANBUL
from predict.model import TERMINAL_RADIUS_M, band_of, build_model, load_tracks, passages, progress_runs
from predict.routes import load_routes

CACHE_SECONDS = 3600
HORIZONS = ((60, 300, "1–5 dk"), (300, 600, "5–10 dk"), (600, 1200, "10–20 dk"), (1200, 1800, "20–30 dk"))


def _summary(errors):
    absolute = [abs(e) / 60 for _, e in errors]
    return {
        "n": len(errors),
        "meanAbsMin": round(statistics.fmean(absolute), 1),
        "within2Pct": round(100 * sum(a <= 2 for a in absolute) / len(absolute)),
        "biasMin": round(statistics.fmean(e for _, e in errors) / 60, 1),
    }


def compute(db_uri, lines):
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        cutoff_dt = datetime.now(ISTANBUL) - timedelta(hours=24)
        cutoff = cutoff_dt.strftime("%Y-%m-%d %H:%M:%S")
        routes = load_routes(conn, set(lines))
        model = build_model(conn, routes, until=cutoff)
        by_line = defaultdict(list)
        for line in sorted({l for l, _ in routes}):
            tracks = load_tracks(conn, line, since=cutoff)
            for (route_line, _), route in routes.items():
                if route_line != line:
                    continue
                for track in tracks.values():
                    for run in progress_runs(route, track):
                        passed = passages(route, run)
                        # One prediction per minute of travel keeps a single trip from dominating.
                        last_t = None
                        for t0, a0 in run:
                            if a0 < TERMINAL_RADIUS_M or (last_t and t0 - last_t < 60):
                                continue
                            last_t = t0
                            band = band_of(t0)
                            for i, t in passed:
                                horizon = t - t0
                                if 60 <= horizon <= 1800 and route.stops[i].dist > a0:
                                    by_line[line].append((horizon, model.eta(route, a0, i, band)[1] - horizon))
    finally:
        conn.close()

    everything = [x for errors in by_line.values() for x in errors]
    if not everything:
        return {"ready": False, "message": "Ölçüm için son 24 saatte yeterli veri yok."}
    return {
        "ready": True,
        "window": f"{cutoff_dt.strftime('%d.%m %H:%M')} – şimdi",
        "overall": _summary(everything),
        "horizons": [
            {"label": label, **_summary(part)}
            for low, high, label in HORIZONS
            if (part := [x for x in everything if low < x[0] <= high])
        ],
        "lines": sorted(
            ({"line": line, **_summary(errors)} for line, errors in by_line.items() if len(errors) >= 50),
            key=lambda r: r["meanAbsMin"],
        ),
        "computedAt": int(time.time()),
    }


class AccuracyCache:
    def __init__(self, db_uri, lines):
        self._db_uri = db_uri
        self._lines = lines
        self._lock = threading.Lock()
        self._value = None
        self._at = 0.0

    def get(self):
        with self._lock:
            if self._value is None or time.time() - self._at > CACHE_SECONDS:
                try:
                    self._value = compute(self._db_uri, self._lines)
                except Exception as exc:  # A report must never take the app down.
                    self._value = {"ready": False, "message": f"Ölçüm hesaplanamadı: {exc}"}
                self._at = time.time()
            return self._value
