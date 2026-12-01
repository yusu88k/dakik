import gzip
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from collector import iett, store

ENVELOPE = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
    '<{m}Response xmlns="http://tempuri.org/"><{m}Result>{body}</{m}Result></{m}Response>'
    "</soap:Body></soap:Envelope>"
)
METHOD = "GetHatOtoKonum_json"

RAW_VEHICLE = {
    "kapino": "A3044",
    "boylam": "28.9496203333333",
    "enlem": "41.0108423333333",
    "hatkodu": "146T",
    "guzergahkodu": "146T_D_D0",
    "hatad": "BOĞAZKÖY / BAHÇEŞEHİR - YENİKAPI",
    "yon": "BOĞAZKÖY SON DURAK",
    "son_konum_zamani": "2026-11-05 20:42:54",
    "yakinDurakKodu": "105161",
}


def response(body, method=METHOD):
    return ENVELOPE.format(m=method, body=body).encode("utf-8")


class ParsingTests(unittest.TestCase):
    def test_reads_json_result(self):
        rows = iett.parse_json_result(response(json.dumps([RAW_VEHICLE])), METHOD)
        self.assertEqual(rows[0]["kapino"], "A3044")

    def test_empty_result_means_no_vehicles(self):
        self.assertEqual(iett.parse_json_result(response(""), METHOD), [])

    def test_soap_fault_is_an_error(self):
        fault = (
            b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
            b"<soap:Fault><faultstring>boom</faultstring></soap:Fault></soap:Body></soap:Envelope>"
        )
        with self.assertRaisesRegex(iett.ApiError, "boom"):
            iett.parse_json_result(fault, METHOD)

    def test_html_error_page_is_an_error(self):
        with self.assertRaises(iett.ApiError):
            iett.parse_json_result(b"<html><body>down", METHOD)

    def test_reads_table_result(self):
        body = (
            '<NewDataSet xmlns=""><Table><YON>D</YON><SIRANO>1</SIRANO></Table>'
            "<Table><YON>G</YON><SIRANO>2</SIRANO></Table></NewDataSet>"
        )
        rows = iett.parse_table_result(response(body, "DurakDetay_GYY"), "DurakDetay_GYY")
        self.assertEqual(rows, [{"YON": "D", "SIRANO": "1"}, {"YON": "G", "SIRANO": "2"}])

    def test_rate_limit_response_is_recognised(self):
        body = b'<l7:policyResult status="Rate limit exceeded." xmlns:l7="x"/>'
        self.assertIsInstance(iett.http_error(METHOD, 500, body), iett.RateLimitError)

    def test_other_server_errors_are_not_rate_limits(self):
        error = iett.http_error(METHOD, 500, b"<html>down</html>")
        self.assertNotIsInstance(error, iett.RateLimitError)

    def test_gzip_body_is_decoded(self):
        self.assertEqual(iett.decode_body(gzip.compress(b"abc"), "gzip"), b"abc")
        self.assertEqual(iett.decode_body(b"abc", None), b"abc")

    def test_broken_gzip_is_an_api_error(self):
        with self.assertRaises(iett.ApiError):
            iett.decode_body(b"not gzip", "gzip")

    def test_line_code_is_escaped(self):
        self.assertIn(b"A&amp;B", iett.build_envelope(METHOD, {"HatKodu": "A&B"}))


class PositionTests(unittest.TestCase):
    def test_valid_vehicle(self):
        position = iett.to_position(RAW_VEHICLE, "146T")
        self.assertEqual(position.route_code, "146T_D_D0")
        self.assertAlmostEqual(position.lat, 41.0108423333333)

    def test_rejects_unusable_records(self):
        broken = [
            {**RAW_VEHICLE, "enlem": None},
            {**RAW_VEHICLE, "boylam": "abc"},
            {**RAW_VEHICLE, "enlem": "0", "boylam": "0"},
            {**RAW_VEHICLE, "kapino": ""},
            {**RAW_VEHICLE, "son_konum_zamani": None},
        ]
        for raw in broken:
            self.assertIsNone(iett.to_position(raw, "146T"), raw)

    def test_falls_back_to_requested_line(self):
        raw = {**RAW_VEHICLE, "hatkodu": None}
        self.assertEqual(iett.to_position(raw, "146T").line, "146T")


class FleetTests(unittest.TestCase):
    NOW = datetime(2026, 11, 5, 20, 45, 0, tzinfo=iett.ISTANBUL)
    RAW = {"KapiNo": "A3044", "Saat": "20:44:30", "Enlem": "41.02", "Boylam": "28.95", "Hiz": "37"}

    def setUp(self):
        self.assignments = {"A3044": iett.to_position(RAW_VEHICLE, "146T")}

    def test_takes_line_from_assignment_and_position_from_fleet(self):
        (position,) = iett.fleet_positions([self.RAW], self.assignments, self.NOW)
        self.assertEqual(position.line, "146T")
        self.assertEqual(position.route_code, "146T_D_D0")
        self.assertEqual(position.seen_at, "2026-11-05 20:44:30")
        self.assertEqual((position.lat, position.speed_kmh), (41.02, 37.0))
        self.assertEqual(position.near_stop, "")

    def test_skips_vehicles_not_on_our_lines(self):
        raw = {**self.RAW, "KapiNo": "Z9999"}
        self.assertEqual(iett.fleet_positions([raw], self.assignments, self.NOW), [])

    def test_skips_stale_records(self):
        raw = {**self.RAW, "Saat": "20:30:00"}
        self.assertEqual(iett.fleet_positions([raw], self.assignments, self.NOW), [])

    def test_clock_before_midnight_gets_yesterdays_date(self):
        now = datetime(2026, 11, 6, 0, 1, 0, tzinfo=iett.ISTANBUL)
        self.assertEqual(iett.fleet_seen_at("23:59:30", now), "2026-11-05 23:59:30")

    def test_unreadable_clock_is_skipped(self):
        self.assertIsNone(iett.fleet_seen_at(None, self.NOW))

    def test_missing_speed_keeps_the_position(self):
        raw = {**self.RAW, "Hiz": None}
        (position,) = iett.fleet_positions([raw], self.assignments, self.NOW)
        self.assertIsNone(position.speed_kmh)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(Path(self.tmp.name) / "test.sqlite")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_same_record_is_stored_once(self):
        position = iett.to_position(RAW_VEHICLE, "146T")
        self.assertEqual(store.save_positions(self.conn, [position], "t1"), 1)
        self.assertEqual(store.save_positions(self.conn, [position], "t2"), 0)
        count, fetched_at = self.conn.execute(
            "SELECT COUNT(*), MIN(fetched_at) FROM positions"
        ).fetchone()
        self.assertEqual((count, fetched_at), (1, "t1"))

    def test_old_database_gains_speed_column(self):
        path = Path(self.tmp.name) / "old.sqlite"
        old = sqlite3.connect(path)
        old.execute(
            "CREATE TABLE positions (kapino TEXT, seen_at TEXT, line TEXT, route_code TEXT,"
            " direction_label TEXT, lat REAL, lon REAL, near_stop TEXT, fetched_at TEXT,"
            " PRIMARY KEY (kapino, seen_at, line)) WITHOUT ROWID"
        )
        old.close()

        conn = store.connect(path)
        position = iett.to_position(RAW_VEHICLE, "146T")
        self.assertEqual(store.save_positions(conn, [position], "t1"), 1)
        conn.close()

    def test_static_refresh_replaces_the_day(self):
        stop = {"YON": "D", "SIRANO": "1", "DURAKKODU": "176601", "DURAKADI": "YENİKAPI",
                "XKOORDINATI": "28.944418", "YKOORDINATI": "41.000406", "ILCEADI": "Fatih"}
        trip = {"SGUZERAH": "146T_D_D0", "SYON": "D", "SGUNTIPI": "C",
                "SSERVISTIPI": "Normal", "DT": "06:00"}
        for _ in range(2):
            store.save_line_static(self.conn, "2026-11-07", "146T", [stop], [trip])

        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM line_stops").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM schedule").fetchone()[0], 1)
        lat, lon = self.conn.execute("SELECT lat, lon FROM line_stops").fetchone()
        self.assertEqual((lat, lon), (41.000406, 28.944418))
        self.assertEqual(store.lines_missing_static(self.conn, "2026-11-07", ["146T", "142"]), ["142"])


if __name__ == "__main__":
    unittest.main()
