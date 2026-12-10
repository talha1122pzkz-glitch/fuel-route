"""Build the local station file from the fuel spreadsheet.

Highway exits in the spreadsheet are not normal street addresses. When a geocode
cache exists, a stop uses that point if it lands near the town. Otherwise the
stop is placed at the town center so the app can still run offline.
"""

import csv
import json
from pathlib import Path

from routing.services.geo import haversine_miles
from routing.services.locations import STATE_CODES, city_coordinate, norm_city

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FUEL_CSV = DATA_DIR / "fuel-prices.csv"
CACHE_PATH = DATA_DIR / "geocode_cache.json"
OUTPUT_PATH = DATA_DIR / "stations.json"
MAX_SNAP_MILES = 45.0


def build_stations():
    cache = {}
    if CACHE_PATH.exists():
        cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))

    best = {}
    skipped_outside_us = 0
    with FUEL_CSV.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            state = row["State"].strip().upper()
            if state not in STATE_CODES:
                skipped_outside_us += 1
                continue
            try:
                price = float(row["Retail Price"])
            except (TypeError, ValueError):
                continue
            station_id = row["OPIS Truckstop ID"].strip()
            current = best.get(station_id)
            if current is not None and price >= current["price"]:
                continue
            best[station_id] = {
                "id": station_id,
                "name": " ".join(row["Truckstop Name"].split()),
                "address": " ".join(row["Address"].split()),
                "city": " ".join(row["City"].split()),
                "state": state,
                "price": price,
            }

    stations = []
    missing_town = 0
    geocoded = 0
    city_center = 0
    for station_id, station in best.items():
        town = _town_point(station["city"], station["state"])
        cached = cache.get(station_id) or {}
        point = None
        source = None
        if "lat" in cached and "lon" in cached:
            lat = float(cached["lat"])
            lon = float(cached["lon"])
            score = float(cached.get("score") or 0)
            near_town = town is None or haversine_miles(lat, lon, town[0], town[1]) <= MAX_SNAP_MILES
            if near_town and score >= 80:
                point = (lat, lon)
                source = "geocoded"
        if point is None and town is not None:
            point = town
            source = "city-center"
        if point is None:
            missing_town += 1
            continue
        station["lat"] = round(point[0], 6)
        station["lon"] = round(point[1], 6)
        station["location_source"] = source
        if source == "geocoded":
            geocoded += 1
        else:
            city_center += 1
        stations.append(station)

    stations.sort(key=lambda item: (item["state"], item["city"], item["name"], item["id"]))
    payload = {
        "station_count": len(stations),
        "geocoded": geocoded,
        "city_center": city_center,
        "missing_town": missing_town,
        "rows_outside_us": skipped_outside_us,
        "price_rule": "lowest retail price for each OPIS truckstop id",
        "stations": stations,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    temporary.replace(OUTPUT_PATH)
    print(
        f"stations {len(stations)} geocoded {geocoded} city-center {city_center} "
        f"missing {missing_town} non-us-rows {skipped_outside_us}"
    )
    return payload


def _town_point(city: str, state: str):
    try:
        return city_coordinate(city, state)
    except Exception:
        alias_city = norm_city(city)
        try:
            return city_coordinate(alias_city, state)
        except Exception:
            return None


if __name__ == "__main__":
    build_stations()
