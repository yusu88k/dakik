"""Backtest: train on data before a cutoff, measure errors on real arrivals after it.

python -m predict.evaluate [--cutoff "2026-11-09 00:00:00"]

Truth is the interpolated moment each bus passed a stop, so it carries about half a
minute of uncertainty. Predictions from one trip are correlated, so the sample count
overstates how much independent evidence there is.
"""

import argparse
import sqlite3
import statistics
import sys
from pathlib import Path

from collector.run import DEFAULT_DB
from predict.model import (
    TERMINAL_RADIUS_M, band_of, build_model, load_tracks, passages, progress_runs,
)
from predict.routes import load_routes

HORIZONS = ((60, 300, "1-5 min"), (300, 600, "5-10 min"), (600, 1200, "10-20 min"), (1200, 1800, "20-30 min"))


def scheduled_speeds(conn):
    """Average speed implied by each line's official length and trip duration."""
    rows = conn.execute(
        "SELECT line, length_km, trip_minutes FROM lines"
        " WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM lines)"
    ).fetchall()
    return {line: km * 1000 / (minutes * 60) for line, km, minutes in rows if km and minutes}


def collect_errors(conn, routes, model, cutoff):
    speeds = scheduled_speeds(conn)
    errors, baseline = [], []
    for line in sorted({line for line, _ in routes}):
        tracks = load_tracks(conn, line, since=cutoff)
        line_routes = [r for (l, _), r in routes.items() if l == line]
        for route in line_routes:
            for track in tracks.values():
                for run in progress_runs(route, track):
                    passed = passages(route, run)
                    for t0, a0 in run:
                        if a0 < TERMINAL_RADIUS_M:
                            continue  # Waiting at the terminal: departure time is unknown.
                        band = band_of(t0)
                        for i, t in passed:
                            horizon = t - t0
                            if not 60 <= horizon <= 1800 or route.stops[i].dist <= a0:
                                continue
                            errors.append((horizon, model.eta(route, a0, i, band)[1] - horizon))
                            if line in speeds:
                                guess = (route.stops[i].dist - a0) / speeds[line]
                                baseline.append((horizon, guess - horizon))
    return errors, baseline


def summarize(name, pairs):
    if not pairs:
        print(f"{name}: no samples")
        return
    absolute = [abs(e) / 60 for _, e in pairs]
    print(
        f"{name}: n={len(pairs):,}  mean abs error {statistics.fmean(absolute):.1f} min"
        f"  median {statistics.median(absolute):.1f} min"
        f"  within 2 min {100 * sum(a <= 2 for a in absolute) / len(absolute):.0f}%"
        f"  bias {statistics.fmean(e for _, e in pairs) / 60:+.1f} min"
    )
    for low, high, label in HORIZONS:
        part = [abs(e) / 60 for h, e in pairs if low < h <= high]
        if part:
            print(f"    {label:>10}: n={len(part):>6,}  mean abs {statistics.fmean(part):.1f} min"
                  f"  within 2 min {100 * sum(a <= 2 for a in part) / len(part):.0f}%")


def main():
    parser = argparse.ArgumentParser(description="Backtest the arrival model.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--cutoff", help='first test moment, e.g. "2026-11-09 00:00:00"')
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    conn = sqlite3.connect(f"file:{Path(args.db).as_posix()}?mode=ro", uri=True)
    cutoff = args.cutoff or conn.execute("SELECT MAX(substr(seen_at, 1, 10)) FROM positions").fetchone()[0] + " 00:00:00"
    routes = load_routes(conn)
    model = build_model(conn, routes, until=cutoff)
    print(f"Trained on data before {cutoff}: {model.sample_count:,} segment samples")
    errors, baseline = collect_errors(conn, routes, model, cutoff)
    summarize("Model", errors)
    summarize("Timetable speed", baseline)


if __name__ == "__main__":
    main()
