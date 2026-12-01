"""Derive Dakik's light and dark map styles from OpenFreeMap's Positron style.

python tools/make_style.py data/raw/positron-style.json web/

Quiet paper-and-ink base map: buses, routes and stops are the only loud things on it.
"""

import copy
import json
import sys
from pathlib import Path

PALETTES = {
    "light": {
        "paper": "#F7F7F7", "residential": "#F1F1F1", "park": "#E9EEE7", "water": "#DCE2E6",
        "waterway": "#CBD3D8", "building": "#E6E6E6", "building_line": "#DADADA",
        "road": "#FFFFFF", "road_casing": "#DCDCDC", "road_minor": "#FFFFFF", "path": "#EAEAEA",
        "rail": "#BDBDBD", "label": "rgba(17,17,17,0.78)", "label_minor": "rgba(17,17,17,0.55)",
        "halo": "#F7F7F7", "water_label": "#6E7C84", "ferry": "#A3B0B7", "airport": "#EEEEEE",
    },
    "dark": {
        "paper": "#0B0B0B", "residential": "#0F0F0F", "park": "#101510", "water": "#151A1E",
        "waterway": "#1A2026", "building": "#181818", "building_line": "#202020",
        "road": "#262626", "road_casing": "#161616", "road_minor": "#1C1C1C", "path": "#191919",
        "rail": "#3A3A3A", "label": "rgba(242,242,242,0.80)", "label_minor": "rgba(242,242,242,0.55)",
        "halo": "#0B0B0B", "water_label": "#7E8A92", "ferry": "#3A4A54", "airport": "#141414",
    },
}

DROP = {
    "landcover_ice_shelf", "landcover_glacier", "boundary_3", "boundary_2", "boundary_disputed",
    "highway-shield-non-us", "highway-shield-us-interstate", "road_shield_us",
    "label_country_1", "label_country_2", "label_country_3", "label_state", "label_other",
    "highway_major_subtle", "highway_motorway_subtle", "waterway_line_label",
    "railway_service", "railway_service_dashline",
}

# Turkish place names: the plain `name` is local (Kadıköy), `name:latin` may drop letters.
TURKISH_NAME = ["coalesce", ["get", "name"], ["get", "name:latin"]]


def build(base, theme):
    p = PALETTES[theme]
    style = copy.deepcopy(base)
    style["name"] = f"Dakik {theme}"
    style["sources"] = {"openmaptiles": base["sources"]["openmaptiles"]}
    layers = []
    for layer in style["layers"]:
        lid = layer["id"]
        if lid in DROP:
            continue
        paint = layer.setdefault("paint", {})
        layout = layer.setdefault("layout", {})

        if lid == "background":
            paint["background-color"] = p["paper"]
        elif lid in ("park", "landcover_wood"):
            paint["fill-color"] = p["park"]
            paint["fill-opacity"] = 0.9
        elif lid == "landuse_residential":
            paint["fill-color"] = p["residential"]
            paint["fill-opacity"] = 0.7
        elif lid == "water":
            paint["fill-color"] = p["water"]
        elif lid == "waterway":
            paint["line-color"] = p["waterway"]
        elif lid == "building":
            layer["minzoom"] = 15
            paint["fill-color"] = p["building"]
            paint["fill-outline-color"] = p["building_line"]
            paint["fill-opacity"] = ["interpolate", ["linear"], ["zoom"], 15, 0, 16, 0.75]
        elif lid.startswith("aeroway"):
            key = "fill-color" if layer["type"] == "fill" else "line-color"
            paint[key] = p["airport"]
        elif lid in ("road_area_pier", "road_pier"):
            key = "fill-color" if layer["type"] == "fill" else "line-color"
            paint[key] = p["paper"]
        elif lid == "highway_path":
            layer["minzoom"] = 16
            paint["line-color"] = p["path"]
        elif lid == "highway_minor":
            layer["minzoom"] = 13
            paint["line-color"] = p["road_minor"]
            paint["line-opacity"] = ["interpolate", ["linear"], ["zoom"], 13, 0.5, 15, 1]
        elif lid.endswith("_casing"):
            paint["line-color"] = p["road_casing"]
        elif lid.endswith("_inner"):
            paint["line-color"] = p["road"]
        elif lid.startswith("railway"):
            if lid.endswith("dashline"):
                paint["line-color"] = p["paper"]
            else:
                paint["line-color"] = p["rail"]
            if lid == "railway":
                layer["minzoom"] = 11
                paint["line-width"] = ["interpolate", ["linear"], ["zoom"], 11, 1, 16, 3, 20, 7]
            if lid == "railway_dashline":
                layer["minzoom"] = 14

        if layer["type"] == "symbol" and "text-field" in layout:
            layout["text-field"] = TURKISH_NAME if lid != "airport" else TURKISH_NAME
            paint["text-halo-color"] = p["halo"]
            paint["text-halo-width"] = 1.4
            paint["text-halo-blur"] = 0.4
            if lid.startswith("water_name"):
                paint["text-color"] = p["water_label"]
            elif lid.startswith("highway-name"):
                paint["text-color"] = p["label_minor"]
                if lid == "highway-name-major":
                    layer["minzoom"] = 13.5
            else:
                paint["text-color"] = p["label"]

        layers.append(layer)
        if lid == "waterway":
            # Ferry routes: the Istanbul cue, drawn quietly.
            layers.append({
                "id": "ferry",
                "type": "line",
                "source": "openmaptiles",
                "source-layer": "transportation",
                "filter": ["==", ["get", "class"], "ferry"],
                "minzoom": 9,
                "paint": {
                    "line-color": p["ferry"],
                    "line-width": ["interpolate", ["linear"], ["zoom"], 9, 0.6, 14, 1.4],
                    "line-dasharray": [3, 3],
                },
            })
    style["layers"] = layers
    return style


def main():
    base = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(sys.argv[2])
    for theme in PALETTES:
        target = out / f"style-{theme}.json"
        target.write_text(json.dumps(build(base, theme), ensure_ascii=False), encoding="utf-8")
        print(f"wrote {target}")


if __name__ == "__main__":
    main()
