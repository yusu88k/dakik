"""Health summary of the collected data: python -m collector.report"""

import argparse
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .run import DEFAULT_DB


def main():
    parser = argparse.ArgumentParser(description="Show collection health.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    path = Path(args.db)
    if not path.exists():
        raise SystemExit(f"No database yet: {path}")

    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    since = (datetime.now(timezone.utc) - timedelta(hours=args.hours)).isoformat(timespec="seconds")

    total, first, last = conn.execute(
        "SELECT COUNT(*), MIN(seen_at), MAX(seen_at) FROM positions"
    ).fetchone()
    size_mb = sum(p.stat().st_size for p in path.parent.glob(path.name + "*")) / 1_000_000
    print(f"Total positions: {total:,} | {first} -> {last} | {size_mb:.1f} MB")
    print(f"\nLast {args.hours} hours:")
    print(f"{'line':<7}{'polls':>7}{'failed':>8}{'max veh':>9}{'new rows':>10}{'rejected':>10}{'avg ms':>8}")

    query = """
        SELECT line, COUNT(*), SUM(ok = 0), MAX(vehicles), SUM(new_rows), SUM(rejected),
               CAST(AVG(latency_ms) AS INTEGER)
        FROM polls WHERE polled_at >= ? GROUP BY line ORDER BY line
    """
    for line, polls, failed, vehicles, new_rows, rejected, latency in conn.execute(query, (since,)):
        print(f"{line:<7}{polls:>7}{failed:>8}{vehicles:>9}{new_rows:>10}{rejected:>10}{latency:>8}")

    errors = conn.execute(
        "SELECT polled_at, line, error FROM polls WHERE ok = 0 ORDER BY id DESC LIMIT 5"
    ).fetchall()
    if errors:
        print("\nLatest errors:")
        for polled_at, line, error in errors:
            print(f"  {polled_at} {line}: {error}")

    stops, trips = conn.execute(
        "SELECT (SELECT COUNT(*) FROM line_stops WHERE snapshot_date = d),"
        "       (SELECT COUNT(*) FROM schedule WHERE snapshot_date = d)"
        " FROM (SELECT MAX(snapshot_date) AS d FROM static_runs)"
    ).fetchone()
    print(f"\nLatest reference data: {stops or 0} line stops, {trips or 0} scheduled trips")


if __name__ == "__main__":
    main()
