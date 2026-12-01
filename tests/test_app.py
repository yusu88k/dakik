import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.board import Board, day_type, fix_mojibake, moving_speed, road_ahead, thin_service
from app.network import Network, fold
from collector.iett import ISTANBUL
from network.build import SCHEMA

STOPS = [
    ("1", "BOĞAZKÖY SON DURAK", 41.000, 28.700, "YENİKAPI", "Arnavutköy", 0),
    ("2", "İÇKENT", 41.010, 28.700, "YENİKAPI", "Arnavutköy", 1),
    ("3", "YENİKAPI ETKİNLİK ALANI", 41.020, 28.700, "BOĞAZKÖY", "Fatih", 0),
    ("4", "İÇKENT", 41.0101, 28.7002, "BOĞAZKÖY", "Arnavutköy", 0),
]


def build_network(path):
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executemany("INSERT INTO stops VALUES (?,?,?,?,?,?,?)", STOPS)
    conn.execute("INSERT INTO lines VALUES ('146T', 'BOĞAZKÖY - YENİKAPI', 37.8, 182.8)")
    conn.executemany("INSERT INTO patterns VALUES (?,?,?,?,?,?,?,?,?,?)", [
        ("146T_G_D0", "146T", "G", 1, "YENİKAPI ETKİNLİK ALANI", "BOĞAZKÖY SON DURAK", 2211.0, 600.0, 0, 3),
        ("146T_D_D0", "146T", "D", 1, "BOĞAZKÖY SON DURAK", "YENİKAPI ETKİNLİK ALANI", 2211.0, 600.0, 0, 3),
    ])
    conn.executemany("INSERT INTO pattern_stops VALUES (?,?,?)", [
        ("146T_G_D0", 1, "1"), ("146T_G_D0", 2, "2"), ("146T_G_D0", 3, "3"),
        ("146T_D_D0", 1, "3"), ("146T_D_D0", 2, "4"), ("146T_D_D0", 3, "1"),
    ])
    conn.commit()
    conn.close()


class NetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        path = Path(cls.tmp.name) / "net.sqlite"
        build_network(path)
        cls.net = Network(path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_fold_matches_typed_turkish(self):
        self.assertEqual(fold("BOĞAZKÖY İçkent"), "bogazkoy ickent")

    def test_search_finds_stops_and_lines_without_turkish_letters(self):
        result = self.net.search("ickent")
        self.assertEqual({s["code"] for s in result["stops"]}, {"2", "4"})
        self.assertEqual([l["code"] for l in self.net.search("146")["lines"]], ["146T"])

    def test_stop_summary_names_direction_and_next_stop(self):
        summary = self.net.stop_summary("2")
        self.assertEqual(summary["towards"], ["YENİKAPI ETKİNLİK ALANI"])
        self.assertEqual(summary["next"], "YENİKAPI ETKİNLİK ALANI")
        self.assertEqual(summary["lines"], ["146T"])

    def test_opposite_stop_is_the_same_name_across_the_road(self):
        self.assertEqual(self.net.opposite("2"), "4")

    def test_nearby_sorted_by_distance(self):
        found = self.net.nearby(41.0099, 28.7, radius_m=300)
        self.assertEqual(found[0][1].code, "2")

    def test_planned_time_at_a_middle_stop_adds_travel_share(self):
        board = Board(self.net, None, None, None, "", "", [])
        now = datetime(2026, 11, 9, 10, 0, tzinfo=ISTANBUL)
        at_stop, headsign, at_origin = board._planned_time("146T_G_D0", "146T", "G", "2", now, "10:30")
        self.assertFalse(at_origin)
        self.assertEqual(headsign, "YENİKAPI ETKİNLİK ALANI")
        self.assertEqual(at_stop.strftime("%H:%M"), "10:35")  # Half the route, half of 10 minutes.


class GlideTests(unittest.TestCase):
    # A straight road north along lon 29.0, about 1.1 km.
    ROAD = [[29.0, 41.0], [29.0, 41.005], [29.0, 41.01]]

    def test_road_ahead_follows_heading(self):
        ahead = road_ahead(41.002, 29.0001, self.ROAD, 0, 300)
        self.assertAlmostEqual(ahead[0][1], 41.002, places=4)
        self.assertGreater(ahead[-1][1], ahead[0][1])          # northbound bus: ahead is north
        back = road_ahead(41.002, 29.0001, self.ROAD, 180, 300)
        self.assertLess(back[-1][1], back[0][1])               # southbound: ahead is south

    def test_road_ahead_is_empty_off_the_road(self):
        self.assertEqual(road_ahead(41.002, 29.01, self.ROAD, 0, 300), [])

    def test_moving_speed_is_average_and_ignores_odd_gaps(self):
        self.assertAlmostEqual(moving_speed([(0, 41.0, 29.0), (60, 41.0027, 29.0)]), 5.0, delta=0.2)
        self.assertEqual(moving_speed([(0, 41.0, 29.0), (60, 41.0, 29.0)]), 0.0)
        self.assertIsNone(moving_speed([(0, 41.0, 29.0), (5, 41.001, 29.0)]))


class ServiceWarningTests(unittest.TestCase):
    def test_mojibake_is_repaired(self):
        self.assertEqual(fix_mojibake("BogazkÃ¶y son durak"), "Bogazköy son durak")
        self.assertEqual(fix_mojibake("Boğazköy"), "Boğazköy")

    def test_thin_service_when_buses_vanish(self):
        day = 86400
        now = datetime(2026, 11, 11, 17, 30, tzinfo=ISTANBUL).timestamp()
        usual = [(now - k * day + m * 1200, 20) for k in (1, 2, 3) for m in (-3, 0, 3)]
        polls = sorted(usual) + [(now - 600, 0)]
        self.assertEqual(thin_service(polls, now), {"now": 0, "usual": 20})
        self.assertIsNone(thin_service(sorted(usual) + [(now - 600, 18)], now))
        self.assertIsNone(thin_service(sorted(usual) + [(now - 4 * 3600, 0)], now))  # too old to tell


class DayTypeTests(unittest.TestCase):
    def test_day_types_match_iett_codes(self):
        self.assertEqual(day_type(datetime(2026, 11, 9)), "I")   # Monday
        self.assertEqual(day_type(datetime(2026, 11, 7)), "C")   # Saturday
        self.assertEqual(day_type(datetime(2026, 11, 8)), "P")   # Sunday


if __name__ == "__main__":
    unittest.main()
