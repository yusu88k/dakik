import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from collector import iett, store
from viewer import server

NOW = datetime(2026, 11, 8, 17, 0, 0, tzinfo=iett.ISTANBUL)


def position(kapino, seen_at, lat, lon, line="146T", speed=30.0):
    return iett.Position(
        kapino=kapino, seen_at=seen_at, line=line, route_code=f"{line}_D_D0",
        direction_label="BOĞAZKÖY SON DURAK", lat=lat, lon=lon, near_stop="", speed_kmh=speed,
    )


class GeometryTests(unittest.TestCase):
    def test_bearings(self):
        self.assertEqual(server.bearing_deg(41.0, 28.7, 41.01, 28.7), 0)
        self.assertEqual(server.bearing_deg(41.0, 28.7, 41.0, 28.71), 90)
        self.assertEqual(server.bearing_deg(41.0, 28.7, 40.99, 28.7), 180)

    def test_distance(self):
        self.assertAlmostEqual(server.distance_m(41.0, 28.7, 41.001, 28.7), 111.2, delta=0.5)


class LiveVehicleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(Path(self.tmp.name) / "test.sqlite")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def live(self, lines=("146T", "142")):
        return server.live_vehicles(self.conn, list(lines), NOW)

    def test_shows_latest_fresh_position_with_heading(self):
        store.save_positions(self.conn, [
            position("A1", "2026-11-08 16:58:00", 41.000, 28.700),
            position("A1", "2026-11-08 16:59:00", 41.001, 28.700),
        ], "t")
        (vehicle,) = self.live()["vehicles"]
        self.assertEqual((vehicle["lat"], vehicle["age"], vehicle["heading"]), (41.001, 60, 0))

    def test_hides_and_counts_stale_vehicles(self):
        store.save_positions(self.conn, [position("A1", "2026-11-08 16:55:00", 41.0, 28.7)], "t")
        result = self.live()
        self.assertEqual((result["vehicles"], result["stale"]), ([], 1))

    def test_no_heading_when_vehicle_barely_moved(self):
        store.save_positions(self.conn, [
            position("A1", "2026-11-08 16:58:00", 41.00000, 28.7),
            position("A1", "2026-11-08 16:59:00", 41.00005, 28.7),
        ], "t")
        self.assertIsNone(self.live()["vehicles"][0]["heading"])

    def test_only_requested_lines(self):
        store.save_positions(self.conn, [
            position("A1", "2026-11-08 16:59:00", 41.0, 28.7, line="146T"),
            position("B2", "2026-11-08 16:59:00", 41.0, 28.7, line="500T"),
        ], "t")
        self.assertEqual([v["kapino"] for v in self.live()["vehicles"]], ["A1"])

    def test_future_timestamp_counts_as_fresh(self):
        store.save_positions(self.conn, [position("A1", "2026-11-08 17:00:20", 41.0, 28.7)], "t")
        self.assertEqual(self.live()["vehicles"][0]["age"], 0)


if __name__ == "__main__":
    unittest.main()
