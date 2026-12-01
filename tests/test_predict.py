import unittest

from predict import model as m
from predict.routes import Route

# Three stops due north, roughly 1.1 km apart.
STOPS = [
    (1, "S1", "Birinci", 41.000, 28.700),
    (2, "S2", "İkinci", 41.010, 28.700),
    (3, "S3", "Üçüncü", 41.020, 28.700),
]


def route(direction="G"):
    stops = STOPS if direction == "G" else list(reversed(STOPS))
    return Route("146T", direction, stops)


def point(t, lat, route_code="146T_G_D0", lon=28.700, speed=30.0):
    return (t, lat, lon, speed, route_code)


class RouteTests(unittest.TestCase):
    def test_distances_and_lookup(self):
        r = route()
        self.assertAlmostEqual(r.stops[1].dist, 1105.7, delta=1)
        self.assertAlmostEqual(r.locate(41.005, 28.7001), r.stops[1].dist / 2, delta=2)
        self.assertEqual(r.segment_at(1200), 1)
        self.assertEqual(list(r.stops_between(0, 1200)), [1])

    def test_far_points_are_off_route(self):
        self.assertIsNone(route().locate(41.005, 28.710))

    def test_near_hint_prefers_the_closer_part_of_a_loop(self):
        # Out and back on the same road: the hint decides which leg the bus is on.
        loop = Route("X", "G", STOPS + [(4, "S4", "Dönüş", 41.010, 28.7002)])
        on_way_back = loop.locate(41.0101, 28.7001, near=loop.stops[3].dist - 100)
        self.assertGreater(on_way_back, loop.stops[2].dist)


class ProgressTests(unittest.TestCase):
    def test_passages_are_interpolated(self):
        # The last point lies past the final stop, so it is matched to the route's end.
        track = [point(0, 41.001), point(100, 41.009), point(200, 41.021)]
        (run,) = m.progress_runs(route(), track)
        passed = m.passages(route(), run)
        self.assertEqual([i for i, _ in passed], [1, 2])
        self.assertAlmostEqual(passed[0][1], 109.1, delta=1)
        self.assertAlmostEqual(passed[1][1], 200, delta=1)

    def test_travel_against_the_route_gives_no_passages(self):
        track = [point(0, 41.019), point(100, 41.009), point(200, 41.001)]
        runs = m.progress_runs(route("G"), track)
        self.assertEqual([p for run in runs for p in m.passages(route("G"), run)], [])

    def test_long_silence_splits_the_run(self):
        track = [point(0, 41.001), point(60, 41.002), point(1000, 41.009), point(1060, 41.010)]
        self.assertEqual(len(m.progress_runs(route(), track)), 2)


class ModelTests(unittest.TestCase):
    def test_learns_segment_times_and_predicts(self):
        r = route()
        model = m.SegmentModel()
        for start in (0, 10_000, 20_000):
            track = [point(start, 41.009), point(start + 120, 41.011), point(start + 300, 41.021)]
            model.add_runs(r, m.progress_runs(r, track))
        model.finalize()

        low, typical, high = model.segment_time(r, 1, m.band_of(0))
        self.assertGreater(typical, 0)
        self.assertLessEqual(low, typical)
        self.assertLessEqual(typical, high)
        eta = model.eta(r, r.stops[1].dist, 2, m.band_of(0))
        self.assertAlmostEqual(eta[1], typical, delta=1)

    def test_falls_back_to_average_speed_without_data(self):
        r = route()
        model = m.SegmentModel().finalize()
        typical = model.eta(r, 0.0, 1, "sabah")[1]
        self.assertAlmostEqual(typical, r.stops[1].dist / m.DEFAULT_SPEED_MS, delta=1)

    def test_passed_stop_has_no_eta(self):
        r = route()
        self.assertIsNone(m.SegmentModel().finalize().eta(r, r.stops[2].dist, 1, "sabah"))


class LiveStateTests(unittest.TestCase):
    def test_movement_beats_a_stale_label(self):
        track = [point(0, 41.012, "146T_G_D0"), point(65, 41.008, "146T_G_D0")]
        chosen, along = m.live_state([route("G"), route("D")], track)
        self.assertEqual(chosen.direction, "D")

    def test_label_decides_when_standing(self):
        track = [point(0, 41.012, "146T_D_D0"), point(65, 41.012, "146T_D_D0")]
        chosen, _ = m.live_state([route("G"), route("D")], track)
        self.assertEqual(chosen.direction, "D")

    def test_off_route_vehicle_has_no_state(self):
        track = [point(0, 41.012, lon=28.75)]
        self.assertIsNone(m.live_state([route("G")], track))


if __name__ == "__main__":
    unittest.main()
