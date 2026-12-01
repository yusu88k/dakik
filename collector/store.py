"""SQLite storage for collected positions and daily reference data."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (
    kapino          TEXT NOT NULL,
    seen_at         TEXT NOT NULL,  -- source time, Istanbul local
    line            TEXT NOT NULL,
    route_code      TEXT NOT NULL,
    direction_label TEXT NOT NULL,
    lat             REAL NOT NULL,
    lon             REAL NOT NULL,
    near_stop       TEXT NOT NULL,
    fetched_at      TEXT NOT NULL,  -- when we first saw this record, UTC
    speed_kmh       REAL,           -- only fleet records carry a speed
    PRIMARY KEY (kapino, seen_at, line)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_positions_line_time ON positions (line, seen_at);

-- One row per request, so gaps in the data can be told apart from quiet hours.
CREATE TABLE IF NOT EXISTS polls (
    id          INTEGER PRIMARY KEY,
    polled_at   TEXT NOT NULL,      -- UTC
    line        TEXT NOT NULL,
    ok          INTEGER NOT NULL,
    vehicles    INTEGER NOT NULL,
    new_rows    INTEGER NOT NULL,
    rejected    INTEGER NOT NULL,
    latency_ms  INTEGER NOT NULL,
    error       TEXT
);

CREATE INDEX IF NOT EXISTS idx_polls_time ON polls (polled_at);

CREATE TABLE IF NOT EXISTS lines (
    snapshot_date TEXT NOT NULL,
    line          TEXT NOT NULL,
    name          TEXT NOT NULL,
    length_km     REAL,
    trip_minutes  REAL,
    PRIMARY KEY (snapshot_date, line)
);

CREATE TABLE IF NOT EXISTS line_stops (
    snapshot_date TEXT NOT NULL,
    line          TEXT NOT NULL,
    direction     TEXT NOT NULL,
    seq           INTEGER NOT NULL,
    stop_code     TEXT NOT NULL,
    stop_name     TEXT NOT NULL,
    lat           REAL,
    lon           REAL,
    district      TEXT NOT NULL,
    PRIMARY KEY (snapshot_date, line, direction, seq)
);

CREATE TABLE IF NOT EXISTS schedule (
    snapshot_date TEXT NOT NULL,
    line          TEXT NOT NULL,
    route_code    TEXT NOT NULL,
    direction     TEXT NOT NULL,
    day_type      TEXT NOT NULL,
    service_type  TEXT NOT NULL,
    departure     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_line ON schedule (snapshot_date, line);

-- Marks a line's reference data as complete for that day.
CREATE TABLE IF NOT EXISTS static_runs (
    snapshot_date TEXT NOT NULL,
    line          TEXT NOT NULL,
    PRIMARY KEY (snapshot_date, line)
);

-- Which line each vehicle was last seen serving. Fleet records carry no line, so this
-- is learned from per-line requests and kept across restarts.
CREATE TABLE IF NOT EXISTS assignments (
    kapino          TEXT PRIMARY KEY,
    line            TEXT NOT NULL,
    route_code      TEXT NOT NULL,
    direction_label TEXT NOT NULL,
    assigned_at     REAL NOT NULL      -- epoch seconds
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS line_refresh (
    line         TEXT PRIMARY KEY,
    refreshed_at REAL NOT NULL,        -- epoch seconds
    vehicles     INTEGER NOT NULL
) WITHOUT ROWID;

-- Lines people looked at in the app; refreshed sooner than the city-wide rotation.
CREATE TABLE IF NOT EXISTS demand (
    line         TEXT PRIMARY KEY,
    requested_at REAL NOT NULL
) WITHOUT ROWID;

-- Latest and previous position of every assigned vehicle, city-wide. Full history is
-- kept in `positions` only for the study lines, so the database stays small.
CREATE TABLE IF NOT EXISTS vehicle_latest (
    kapino          TEXT PRIMARY KEY,
    line            TEXT NOT NULL,
    route_code      TEXT NOT NULL,
    direction_label TEXT NOT NULL,
    lat             REAL NOT NULL,
    lon             REAL NOT NULL,
    speed_kmh       REAL,
    seen_at         TEXT NOT NULL,
    prev_lat        REAL,
    prev_lon        REAL,
    prev_seen_at    TEXT
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_vehicle_latest_line ON vehicle_latest (line, seen_at);

-- Every fleet vehicle's latest and previous position, line known or not. The app can
-- infer a line from movement along a route when the per-line requests have not yet.
CREATE TABLE IF NOT EXISTS fleet_latest (
    kapino       TEXT PRIMARY KEY,
    lat          REAL NOT NULL,
    lon          REAL NOT NULL,
    speed_kmh    REAL,
    seen_at      TEXT NOT NULL,
    prev_lat     REAL,
    prev_lon     REAL,
    prev_seen_at TEXT
) WITHOUT ROWID;
"""


def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(positions)")}
    if "speed_kmh" not in columns:  # Databases created before speed was collected.
        conn.execute("ALTER TABLE positions ADD COLUMN speed_kmh REAL")
    return conn


def save_positions(conn, positions, fetched_at):
    """Insert positions, ignoring ones we already have. Returns the new row count."""
    before = conn.total_changes
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO positions (kapino, seen_at, line, route_code,"
            " direction_label, lat, lon, near_stop, fetched_at, speed_kmh)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (p.kapino, p.seen_at, p.line, p.route_code, p.direction_label,
                 p.lat, p.lon, p.near_stop, fetched_at, p.speed_kmh)
                for p in positions
            ],
        )
    return conn.total_changes - before


def save_poll(conn, polled_at, line, ok, vehicles, new_rows, rejected, latency_ms, error=None):
    with conn:
        conn.execute(
            "INSERT INTO polls (polled_at, line, ok, vehicles, new_rows, rejected, latency_ms, error)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (polled_at, line, int(ok), vehicles, new_rows, rejected, latency_ms, error),
        )


def requests_since(conn, since_iso, line_only=False):
    """Requests sent to the position service since a UTC ISO time (our quota ledger)."""
    query = "SELECT COUNT(*) FROM polls WHERE polled_at >= ?"
    if line_only:
        query += " AND line != 'FLEET'"
    return conn.execute(query, (since_iso,)).fetchone()[0]


def load_assignments(conn, min_assigned_at):
    """kapino -> Position template (line, route, label) for recent assignments."""
    from .iett import Position

    return {
        kapino: Position(kapino, "", line, route_code, label, 0.0, 0.0, "")
        for kapino, line, route_code, label in conn.execute(
            "SELECT kapino, line, route_code, direction_label FROM assignments WHERE assigned_at >= ?",
            (min_assigned_at,),
        )
    }


def seed_assignments_from_positions(conn, since_local, now_epoch):
    """Recover assignments from recent history when the table is still empty (first run)."""
    if conn.execute("SELECT 1 FROM assignments LIMIT 1").fetchone():
        return 0
    rows = conn.execute(
        """
        SELECT p.kapino, p.line, p.route_code, p.direction_label FROM positions AS p
        JOIN (SELECT kapino, MAX(seen_at) AS seen_at FROM positions
              WHERE seen_at >= ? AND route_code != '' GROUP BY kapino) AS latest
          ON p.kapino = latest.kapino AND p.seen_at = latest.seen_at
        WHERE p.route_code != ''
        """,
        (since_local,),
    ).fetchall()
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO assignments VALUES (?,?,?,?,?)",
            [(*row, now_epoch) for row in rows],
        )
        conn.executemany(
            "INSERT OR IGNORE INTO line_refresh VALUES (?,?,0)",
            [(line, now_epoch) for line in {row[1] for row in rows}],
        )
    return len(rows)


def save_assignments(conn, line, positions, now_epoch):
    """Record the vehicles a line request returned, replacing that line's old list."""
    with conn:
        kapinos = [p.kapino for p in positions]
        if kapinos:
            marks = ",".join("?" * len(kapinos))
            conn.execute(
                f"DELETE FROM assignments WHERE line = ? AND kapino NOT IN ({marks})",
                (line, *kapinos),
            )
        else:
            conn.execute("DELETE FROM assignments WHERE line = ?", (line,))
        conn.executemany(
            "INSERT OR REPLACE INTO assignments VALUES (?,?,?,?,?)",
            [(p.kapino, p.line, p.route_code, p.direction_label, now_epoch) for p in positions],
        )
        conn.execute(
            "INSERT OR REPLACE INTO line_refresh VALUES (?,?,?)", (line, now_epoch, len(positions))
        )


def last_refreshes(conn):
    return dict(conn.execute("SELECT line, refreshed_at FROM line_refresh"))


def recent_demand(conn, since_epoch):
    return [row[0] for row in conn.execute(
        "SELECT line FROM demand WHERE requested_at >= ? ORDER BY requested_at DESC", (since_epoch,)
    )]


def record_demand(conn, line, now_epoch):
    with conn:
        conn.execute("INSERT OR REPLACE INTO demand VALUES (?,?)", (line, now_epoch))


def upsert_latest(conn, positions):
    """Keep each vehicle's newest position and the one before it."""
    with conn:
        conn.executemany(
            """
            INSERT INTO vehicle_latest
                (kapino, line, route_code, direction_label, lat, lon, speed_kmh, seen_at)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(kapino) DO UPDATE SET
                prev_lat = vehicle_latest.lat,
                prev_lon = vehicle_latest.lon,
                prev_seen_at = vehicle_latest.seen_at,
                line = excluded.line,
                route_code = excluded.route_code,
                direction_label = excluded.direction_label,
                lat = excluded.lat,
                lon = excluded.lon,
                speed_kmh = COALESCE(excluded.speed_kmh, vehicle_latest.speed_kmh),
                seen_at = excluded.seen_at
            WHERE excluded.seen_at > vehicle_latest.seen_at
            """,
            [(p.kapino, p.line, p.route_code, p.direction_label, p.lat, p.lon, p.speed_kmh, p.seen_at)
             for p in positions],
        )


def upsert_fleet(conn, rows):
    """rows: (kapino, lat, lon, speed, seen_at). Keeps each vehicle's newest and previous fix."""
    with conn:
        conn.executemany(
            """
            INSERT INTO fleet_latest (kapino, lat, lon, speed_kmh, seen_at) VALUES (?,?,?,?,?)
            ON CONFLICT(kapino) DO UPDATE SET
                prev_lat = fleet_latest.lat,
                prev_lon = fleet_latest.lon,
                prev_seen_at = fleet_latest.seen_at,
                lat = excluded.lat,
                lon = excluded.lon,
                speed_kmh = excluded.speed_kmh,
                seen_at = excluded.seen_at
            WHERE excluded.seen_at > fleet_latest.seen_at
            """,
            rows,
        )


def lines_missing_static(conn, snapshot_date, lines):
    done = {
        row[0]
        for row in conn.execute(
            "SELECT line FROM static_runs WHERE snapshot_date = ?", (snapshot_date,)
        )
    }
    return [line for line in lines if line not in done]


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def save_line_info(conn, snapshot_date, raw_lines, wanted):
    rows = [
        (snapshot_date, raw["SHATKODU"], raw.get("SHATADI") or "",
         _float_or_none(raw.get("HAT_UZUNLUGU")), _float_or_none(raw.get("SEFER_SURESI")))
        for raw in raw_lines
        if raw.get("SHATKODU") in wanted
    ]
    with conn:
        conn.executemany("INSERT OR REPLACE INTO lines VALUES (?,?,?,?,?)", rows)


def save_line_static(conn, snapshot_date, line, raw_stops, raw_schedule):
    """Replace one line's stops and schedule for the day, all or nothing."""
    stops = [
        (snapshot_date, line, s.get("YON", ""), int(s["SIRANO"]), s.get("DURAKKODU", ""),
         s.get("DURAKADI", ""), _float_or_none(s.get("YKOORDINATI")),
         _float_or_none(s.get("XKOORDINATI")), s.get("ILCEADI", ""))
        for s in raw_stops
    ]
    trips = [
        (snapshot_date, line, t.get("SGUZERAH") or "", t.get("SYON") or "",
         t.get("SGUNTIPI") or "", t.get("SSERVISTIPI") or "", t.get("DT") or "")
        for t in raw_schedule
    ]
    with conn:
        conn.execute("DELETE FROM line_stops WHERE snapshot_date=? AND line=?", (snapshot_date, line))
        conn.execute("DELETE FROM schedule WHERE snapshot_date=? AND line=?", (snapshot_date, line))
        conn.executemany("INSERT INTO line_stops VALUES (?,?,?,?,?,?,?,?,?)", stops)
        conn.executemany("INSERT INTO schedule VALUES (?,?,?,?,?,?,?)", trips)
        conn.execute("INSERT OR REPLACE INTO static_runs VALUES (?,?)", (snapshot_date, line))
