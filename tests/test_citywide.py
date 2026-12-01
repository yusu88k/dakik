import tempfile
import unittest
from pathlib import Path

from collector import iett, run, store


def position(kapino, line, seen_at="2026-11-09 21:00:00", lat=41.0, lon=28.7, speed=None):
    return iett.Position(kapino, seen_at, line, f"{line}_G_D0", "YENİKAPI", lat, lon, "", speed)


class ChooseLineTests(unittest.TestCase):
    NOW = 100_000.0

    def test_study_lines_come_first(self):
        refreshed = {"146T": self.NOW - 4000, "500T": 0.0}
        self.assertEqual(run.choose_next_line(["146T"], ["500T"], ["34"], refreshed, self.NOW), "146T")

    def test_then_lines_people_opened(self):
        refreshed = {"146T": self.NOW - 60}
        self.assertEqual(run.choose_next_line(["146T"], ["500T"], ["34"], refreshed, self.NOW), "500T")

    def test_then_the_longest_unseen_city_line(self):
        refreshed = {"146T": self.NOW, "34": self.NOW - 30_000, "35": self.NOW - 90_000}
        self.assertEqual(run.choose_next_line(["146T"], [], ["34", "35"], refreshed, self.NOW), "35")

    def test_nothing_due(self):
        refreshed = {"146T": self.NOW, "34": self.NOW}
        self.assertIsNone(run.choose_next_line(["146T"], [], ["34"], refreshed, self.NOW))


class CityStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(Path(self.tmp.name) / "t.sqlite")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_assignments_replace_a_lines_old_vehicles(self):
        store.save_assignments(self.conn, "500T", [position("A1", "500T"), position("A2", "500T")], 10)
        store.save_assignments(self.conn, "500T", [position("A2", "500T")], 20)
        self.assertEqual(sorted(store.load_assignments(self.conn, 0)), ["A2"])
        store.save_assignments(self.conn, "500T", [], 30)
        self.assertEqual(store.load_assignments(self.conn, 0), {})

    def test_vehicle_moving_to_another_line_is_reassigned(self):
        store.save_assignments(self.conn, "500T", [position("A1", "500T")], 10)
        store.save_assignments(self.conn, "34", [position("A1", "34")], 20)
        self.assertEqual(store.load_assignments(self.conn, 0)["A1"].line, "34")

    def test_latest_keeps_previous_position_and_ignores_old_records(self):
        store.upsert_latest(self.conn, [position("A1", "500T", "2026-11-09 21:00:00", lat=41.0)])
        store.upsert_latest(self.conn, [position("A1", "500T", "2026-11-09 21:01:05", lat=41.1, speed=30.0)])
        store.upsert_latest(self.conn, [position("A1", "500T", "2026-11-09 20:59:00", lat=40.9)])
        row = self.conn.execute(
            "SELECT lat, prev_lat, seen_at, prev_seen_at, speed_kmh FROM vehicle_latest"
        ).fetchone()
        self.assertEqual(row, (41.1, 41.0, "2026-11-09 21:01:05", "2026-11-09 21:00:00", 30.0))

    def test_quota_ledger_counts_line_requests_separately(self):
        store.save_poll(self.conn, "2026-11-09T18:00:00+00:00", "FLEET", True, 0, 0, 0, 1)
        store.save_poll(self.conn, "2026-11-09T18:00:10+00:00", "500T", True, 0, 0, 0, 1)
        self.assertEqual(store.requests_since(self.conn, "2026-11-09T17:30:00+00:00"), 2)
        self.assertEqual(store.requests_since(self.conn, "2026-11-09T17:30:00+00:00", line_only=True), 1)

    def test_first_run_recovers_assignments_from_history(self):
        store.save_positions(self.conn, [position("A1", "146T", "2026-11-09 21:00:00")], "t")
        self.assertEqual(store.seed_assignments_from_positions(self.conn, "2026-11-09 20:00:00", 5), 1)
        self.assertEqual(store.load_assignments(self.conn, 0)["A1"].route_code, "146T_G_D0")
        self.assertEqual(store.seed_assignments_from_positions(self.conn, "2026-11-09 20:00:00", 6), 0)


if __name__ == "__main__":
    unittest.main()
