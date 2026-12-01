"""Collection loop. Run from the project folder with: python -m collector.run"""

import argparse
import gc
import logging
import logging.handlers
import socket
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import iett, store

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "iett.sqlite"
DEFAULT_LINES = ROOT / "lines.txt"
LOG_FILE = ROOT / "logs" / "collector.log"

# The position service refuses a client after 100 requests in an hour. One fleet
# request per 65 seconds (~55 an hour) gives every vehicle's position; the rest of the
# budget goes to per-line requests, which say which line each vehicle serves.
DEFAULT_INTERVAL_SECONDS = 65
FLEET_POLL_NAME = "FLEET"
HOURLY_LIMIT = 90               # Stay below the real limit of 100.
LINE_REQUESTS_PER_HOUR = 32
STUDY_REFRESH_SECONDS = 1200    # Lines whose full history we keep; new trips show up within 20 min.
DEMAND_REFRESH_SECONDS = 1200   # Lines someone opened in the app recently.
DEMAND_WINDOW_SECONDS = 7200
ROTATION_REFRESH_SECONDS = 6 * 3600
ASSIGNMENT_MAX_AGE_SECONDS = 36 * 3600
DEFAULT_NETWORK = ROOT / "data" / "network.sqlite"
PAUSE_BETWEEN_REQUESTS_SECONDS = 0.3
MAX_BACKOFF_SECONDS = 300
RATE_LIMIT_PAUSE_SECONDS = 1800
CRASH_RETRY_SECONDS = 60
STATIC_RETRY_SECONDS = 3600
LOCK_PORT = 47291

log = logging.getLogger("collector")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_lines(path):
    lines = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            lines.append(line)
    if not lines:
        raise SystemExit(f"{path} does not list any lines")
    return lines


def setup_logging():
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handlers = [
        logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        ),
    ]
    if sys.stdout is not None:  # pythonw, used at Windows startup, has no console.
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def _kernel32():
    """kernel32 with explicit types; without them the process handle is truncated on 64-bit."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.SetPriorityClass.restype = wintypes.BOOL
    kernel32.SetProcessWorkingSetSize.argtypes = (
        wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t
    )
    kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL
    return kernel32


def lower_priority():
    """Let everything else on the PC go first."""
    if sys.platform != "win32":
        return
    below_normal = 0x4000
    kernel32 = _kernel32()
    if not kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), below_normal):
        log.warning("Could not lower process priority")


def release_memory():
    """Hand unused memory back to Windows while we wait for the next cycle."""
    gc.collect()
    if sys.platform != "win32":
        return
    import ctypes

    kernel32 = _kernel32()
    trim_all = ctypes.c_size_t(-1).value
    kernel32.SetProcessWorkingSetSize(kernel32.GetCurrentProcess(), trim_all, trim_all)


def acquire_single_instance_lock():
    """Hold a local port so a second collector exits instead of doubling the load."""
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        raise SystemExit("Collector is already running.")
    return lock


def all_network_lines(network_path):
    """Every line code in the static network, or an empty list if it is not built yet."""
    import sqlite3

    path = Path(network_path)
    if not path.exists():
        return []
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [row[0] for row in conn.execute("SELECT DISTINCT line FROM patterns ORDER BY line")]
    finally:
        conn.close()


def choose_next_line(study, demand, city_lines, refreshed, now_epoch):
    """The line most worth spending one request on, or None if nothing is due.

    Study lines first (they feed the model), then lines people are looking at, then a
    slow city-wide rotation that visits the longest-unseen line.
    """
    def age(line):
        return now_epoch - refreshed.get(line, 0.0)

    due_study = [l for l in study if age(l) >= STUDY_REFRESH_SECONDS]
    if due_study:
        return max(due_study, key=age)
    due_demand = [l for l in demand if age(l) >= DEMAND_REFRESH_SECONDS]
    if due_demand:
        return max(due_demand, key=age)
    due_city = [l for l in city_lines if age(l) >= ROTATION_REFRESH_SECONDS]
    if due_city:
        return max(due_city, key=age)
    return None


def line_budget_left(conn, now):
    hour_ago = (now - timedelta(hours=1)).isoformat(timespec="seconds")
    total = store.requests_since(conn, hour_ago)
    lines_used = store.requests_since(conn, hour_ago, line_only=True)
    return total < HOURLY_LIMIT - 1 and lines_used < LINE_REQUESTS_PER_HOUR


def poll_line(conn, line, assignments, study):
    """Poll one line and learn which vehicles serve it. Returns True on success."""
    started = time.monotonic()
    polled_at = utc_now()
    try:
        positions, rejected = iett.fetch_line_positions(line)
    except iett.ApiError as exc:
        latency = int((time.monotonic() - started) * 1000)
        store.save_poll(conn, polled_at, line, False, 0, 0, 0, latency, str(exc))
        if isinstance(exc, iett.RateLimitError):
            raise
        log.warning("%s failed: %s", line, exc)
        return False

    latency = int((time.monotonic() - started) * 1000)
    new_rows = store.save_positions(conn, positions, polled_at) if line in study else 0
    store.save_poll(conn, polled_at, line, True, len(positions), new_rows, rejected, latency)
    store.save_assignments(conn, line, positions, time.time())
    store.upsert_latest(conn, positions)

    for kapino in [k for k, p in assignments.items() if p.line == line]:
        del assignments[kapino]
    assignments.update({p.kapino: p for p in positions})
    return True


def poll_fleet(conn, assignments, study):
    """Fetch all vehicles in one request and keep the ones whose line we know."""
    started = time.monotonic()
    polled_at = utc_now()
    try:
        raw_rows = iett.fetch_fleet()
    except iett.ApiError as exc:
        latency = int((time.monotonic() - started) * 1000)
        store.save_poll(conn, polled_at, FLEET_POLL_NAME, False, 0, 0, 0, latency, str(exc))
        if isinstance(exc, iett.RateLimitError):
            raise
        log.warning("Fleet request failed: %s", exc)
        return False

    latency = int((time.monotonic() - started) * 1000)
    now = datetime.now(iett.ISTANBUL)
    store.upsert_fleet(conn, iett.fleet_fixes(raw_rows, now))
    positions = iett.fleet_positions(raw_rows, assignments, now)
    new_rows = store.save_positions(conn, [p for p in positions if p.line in study], polled_at)
    store.upsert_latest(conn, positions)
    store.save_poll(conn, polled_at, FLEET_POLL_NAME, True, len(positions), new_rows, 0, latency)
    return True


def refresh_static(conn, lines):
    """Fetch today's stops and schedule for lines that do not have them yet."""
    today = date.today().isoformat()
    missing = store.lines_missing_static(conn, today, lines)
    if not missing:
        return

    log.info("Refreshing reference data for %d lines", len(missing))
    try:
        store.save_line_info(conn, today, iett.fetch_lines(), set(lines))
    except iett.ApiError as exc:
        log.warning("Line list failed: %s", exc)

    for line in missing:
        try:
            stops = iett.fetch_line_stops(line)
            schedule = iett.fetch_schedule(line)
        except iett.ApiError as exc:
            log.warning("Reference data for %s failed: %s", line, exc)
            continue
        store.save_line_static(conn, today, line, stops, schedule)
        time.sleep(PAUSE_BETWEEN_REQUESTS_SECONDS)


def run(db_path, lines_path, interval, cycles, network_path=DEFAULT_NETWORK):
    lines = read_lines(lines_path)
    study = set(lines)
    city_lines = all_network_lines(network_path)
    conn = store.connect(db_path)
    two_hours_ago = (datetime.now(iett.ISTANBUL) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    seeded = store.seed_assignments_from_positions(conn, two_hours_ago, time.time())
    if seeded:
        log.info("Recovered %d vehicle assignments from recent positions", seeded)
    assignments = store.load_assignments(conn, time.time() - ASSIGNMENT_MAX_AGE_SECONDS)
    log.info(
        "Collecting every %ds: %d study lines, %d city lines, %d known vehicle assignments",
        interval, len(lines), len(city_lines), len(assignments),
    )

    failed_cycles = 0
    next_static_check = 0.0
    completed = 0

    while cycles is None or completed < cycles:
        started = time.monotonic()

        if started >= next_static_check:
            refresh_static(conn, lines)
            next_static_check = started + STATIC_RETRY_SECONDS

        try:
            fleet_ok = poll_fleet(conn, assignments, study)
            now = datetime.now(timezone.utc)
            if line_budget_left(conn, now):
                line = choose_next_line(
                    lines,
                    store.recent_demand(conn, time.time() - DEMAND_WINDOW_SECONDS),
                    city_lines,
                    store.last_refreshes(conn),
                    time.time(),
                )
                if line:
                    time.sleep(PAUSE_BETWEEN_REQUESTS_SECONDS)
                    poll_line(conn, line, assignments, study)
        except iett.RateLimitError:
            completed += 1
            log.warning("Rate limit reached, pausing %d seconds", RATE_LIMIT_PAUSE_SECONDS)
            if cycles is None or completed < cycles:
                time.sleep(RATE_LIMIT_PAUSE_SECONDS)
            continue
        except Exception:
            # Unattended at startup: keep going instead of silently stopping for the day.
            completed += 1
            log.exception("Unexpected error, retrying in %d seconds", CRASH_RETRY_SECONDS)
            if cycles is None or completed < cycles:
                time.sleep(CRASH_RETRY_SECONDS)
            continue

        completed += 1
        failed_cycles = 0 if fleet_ok else failed_cycles + 1
        log.info("Cycle %d: fleet %s, %d vehicles assigned",
                 completed, "ok" if fleet_ok else "failed", len(assignments))

        if cycles is not None and completed >= cycles:
            break
        release_memory()
        wait = min(MAX_BACKOFF_SECONDS, interval * 2**failed_cycles)
        time.sleep(max(0.0, wait - (time.monotonic() - started)))

    conn.close()


def main():
    parser = argparse.ArgumentParser(description="Collect live IETT bus positions.")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--lines", default=str(DEFAULT_LINES))
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--cycles", type=int, help="stop after this many cycles")
    args = parser.parse_args()

    setup_logging()
    lock = acquire_single_instance_lock()
    lower_priority()
    try:
        run(args.db, args.lines, args.interval, args.cycles)
    except KeyboardInterrupt:
        log.info("Stopped.")
    finally:
        lock.close()


if __name__ == "__main__":
    main()
