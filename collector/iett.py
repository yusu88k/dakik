"""Client and parsers for IETT's official SOAP services (standard library only).

Service list: https://data.ibb.gov.tr/dataset/iett-ibb-web-servisi
No API key is needed. The documentation lists no rate limit, but the gateway
enforces one: FiloDurum/SeferGerceklesme.asmx refused us after exactly 100 requests
on 2026-11-07, for both of its position methods. Other services kept working.
"""

import gzip
import json
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Optional
from xml.sax.saxutils import escape

BASE = "https://api.ibb.gov.tr/iett"
FLEET_URL = f"{BASE}/FiloDurum/SeferGerceklesme.asmx"
MAIN_DATA_URL = f"{BASE}/UlasimAnaVeri/HatDurakGuzergah.asmx"
STOP_DETAIL_URL = f"{BASE}/ibb/ibb.asmx"
SCHEDULE_URL = f"{BASE}/UlasimAnaVeri/PlanlananSeferSaati.asmx"

USER_AGENT = "iett-tahmin-collector/0.1"
NAMESPACE = "http://tempuri.org/"

# Loose box around Istanbul, used only to reject obviously broken coordinates.
LAT_RANGE = (40.7, 41.7)
LON_RANGE = (27.9, 29.95)

ISTANBUL = timezone(timedelta(hours=3))
MAX_FLEET_AGE = timedelta(minutes=10)
FUTURE_TOLERANCE = timedelta(minutes=5)


class ApiError(Exception):
    """The service failed, or answered with something we cannot read."""


class RateLimitError(ApiError):
    """The gateway refused the request because our quota is used up."""


@dataclass(frozen=True)
class Position:
    kapino: str
    seen_at: str  # Source timestamp, Istanbul local time: "YYYY-MM-DD HH:MM:SS"
    line: str
    route_code: str
    direction_label: str
    lat: float
    lon: float
    near_stop: str
    speed_kmh: Optional[float] = None


def _local_name(tag):
    return tag.rsplit("}", 1)[-1]


def build_envelope(method, params):
    fields = "".join(
        f"<{name}>{escape(str(value))}</{name}>" for name, value in params.items()
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        f'<soap:Body><{method} xmlns="{NAMESPACE}">{fields}</{method}></soap:Body>'
        "</soap:Envelope>"
    ).encode("utf-8")


def _find_result(xml_bytes, method):
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ApiError(f"{method}: unreadable XML: {exc}") from exc

    for element in root.iter():
        name = _local_name(element.tag)
        if name == "Fault":
            detail = " ".join(text.strip() for text in element.itertext() if text.strip())
            raise ApiError(f"{method}: SOAP fault: {detail[:200]}")
        if name == f"{method}Result":
            return element
    raise ApiError(f"{method}: result element missing")


def parse_json_result(xml_bytes, method):
    text = (_find_result(xml_bytes, method).text or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ApiError(f"{method}: unreadable JSON: {exc}") from exc
    if not isinstance(data, list):
        raise ApiError(f"{method}: expected a list, got {type(data).__name__}")
    return data


def parse_table_result(xml_bytes, method):
    """Read the <NewDataSet><Table>...</Table></NewDataSet> style of response."""
    rows = []
    for element in _find_result(xml_bytes, method).iter():
        if _local_name(element.tag) == "Table":
            rows.append(
                {_local_name(child.tag): (child.text or "").strip() for child in element}
            )
    return rows


def http_error(method, status, body):
    if b"Rate limit exceeded" in body:
        return RateLimitError(f"{method}: rate limit exceeded")
    return ApiError(f"{method}: HTTP {status}")


def decode_body(body, content_encoding):
    """Undo gzip when the server used it. The fleet response shrinks about 7 times."""
    if (content_encoding or "").lower() != "gzip":
        return body
    try:
        return gzip.decompress(body)
    except (OSError, EOFError) as exc:
        raise ApiError(f"broken gzip response: {exc}") from exc


def _post(url, method, params, timeout):
    request = urllib.request.Request(
        url,
        data=build_envelope(method, params),
        headers={
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": f'"{NAMESPACE}{method}"',
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "gzip",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return decode_body(response.read(), response.headers.get("Content-Encoding"))
    except urllib.error.HTTPError as exc:
        body = decode_body(exc.read(), exc.headers.get("Content-Encoding"))
        raise http_error(method, exc.code, body) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ApiError(f"{method}: connection failed: {exc}") from exc


def _coordinates(lat_text, lon_text):
    """Return (lat, lon) as floats, or None if they are not a place in Istanbul."""
    try:
        lat = float(lat_text)
        lon = float(lon_text)
    except (TypeError, ValueError):
        return None
    in_istanbul = (
        LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1]
    )
    return (lat, lon) if in_istanbul else None


def to_position(raw, requested_line):
    """Turn one raw vehicle record into a Position, or None if it is unusable."""
    kapino = (raw.get("kapino") or "").strip()
    seen_at = (raw.get("son_konum_zamani") or "").strip()
    coordinates = _coordinates(raw.get("enlem"), raw.get("boylam"))
    if not kapino or len(seen_at) != 19 or coordinates is None:
        return None
    lat, lon = coordinates

    return Position(
        kapino=kapino,
        seen_at=seen_at,
        line=(raw.get("hatkodu") or requested_line).strip(),
        route_code=(raw.get("guzergahkodu") or "").strip(),
        direction_label=(raw.get("yon") or "").strip(),
        lat=lat,
        lon=lon,
        near_stop=str(raw.get("yakinDurakKodu") or "").strip(),
    )


def fleet_seen_at(clock_text, now):
    """Date a fleet record, which only carries a clock time. None if it is stale."""
    try:
        clock = datetime.strptime(clock_text, "%H:%M:%S").time()
    except (TypeError, ValueError):
        return None

    seen = datetime.combine(now.date(), clock, tzinfo=ISTANBUL)
    if seen > now + FUTURE_TOLERANCE:
        seen -= timedelta(days=1)  # Clock time from just before midnight.
    if now - seen > MAX_FLEET_AGE:
        return None
    return seen.strftime("%Y-%m-%d %H:%M:%S")


def fleet_positions(raw_rows, assignments, now):
    """Build Positions for fresh fleet records of vehicles assigned to our lines.

    Fleet records have no line, so line and route come from `assignments`, a dict
    of kapino to the vehicle's latest Position from the per-line service.
    """
    positions = []
    for raw in raw_rows:
        assigned = assignments.get((raw.get("KapiNo") or "").strip())
        if assigned is None:
            continue
        seen_at = fleet_seen_at(raw.get("Saat"), now)
        coordinates = _coordinates(raw.get("Enlem"), raw.get("Boylam"))
        if seen_at is None or coordinates is None:
            continue
        try:
            speed = float(raw.get("Hiz"))
        except (TypeError, ValueError):
            speed = None
        positions.append(
            replace(
                assigned,
                seen_at=seen_at,
                lat=coordinates[0],
                lon=coordinates[1],
                near_stop="",
                speed_kmh=speed,
            )
        )
    return positions


def fleet_fixes(raw_rows, now):
    """(kapino, lat, lon, speed, seen_at) for every fresh, usable fleet record."""
    fixes = []
    for raw in raw_rows:
        kapino = (raw.get("KapiNo") or "").strip()
        seen_at = fleet_seen_at(raw.get("Saat"), now)
        coordinates = _coordinates(raw.get("Enlem"), raw.get("Boylam"))
        if not kapino or seen_at is None or coordinates is None:
            continue
        try:
            speed = float(raw.get("Hiz"))
        except (TypeError, ValueError):
            speed = None
        fixes.append((kapino, coordinates[0], coordinates[1], speed, seen_at))
    return fixes


def fetch_fleet(timeout=40):
    """Return raw records for every vehicle, in a single request."""
    method = "GetFiloAracKonum_json"
    return parse_json_result(_post(FLEET_URL, method, {}, timeout), method)


def fetch_line_positions(line, timeout=25):
    """Return (positions, rejected_count) for one line."""
    method = "GetHatOtoKonum_json"
    body = _post(FLEET_URL, method, {"HatKodu": line}, timeout)
    raw_rows = parse_json_result(body, method)
    positions = [p for p in (to_position(row, line) for row in raw_rows) if p]
    return positions, len(raw_rows) - len(positions)


def fetch_lines(timeout=40):
    method = "GetHat_json"
    return parse_json_result(_post(MAIN_DATA_URL, method, {"HatKodu": ""}, timeout), method)


def fetch_line_stops(line, timeout=40):
    method = "DurakDetay_GYY"
    return parse_table_result(_post(STOP_DETAIL_URL, method, {"hat_kodu": line}, timeout), method)


def fetch_schedule(line, timeout=40):
    method = "GetPlanlananSeferSaati_json"
    return parse_json_result(_post(SCHEDULE_URL, method, {"HatKodu": line}, timeout), method)
