"""In-memory truck stops and a grid index for fast 'near this road' lookups."""

import json
import math
import threading
from collections import defaultdict
from dataclasses import dataclass

from routing.services.geo import haversine_miles, resample_route

DATA_DIR_NAME = "data"
CELL_DEGREES = 0.5
_LOCK = threading.Lock()
_STATE = {"mtime": None, "index": None, "meta": None}


@dataclass(slots=True)
class Station:
    id: str
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lon: float
    location_source: str


@dataclass(slots=True)
class Candidate:
    mile: float
    price: float
    detour_miles: float
    station: Station


class StationIndex:
    def __init__(self, stations: list[Station]):
        self.stations = stations
        self.cells = defaultdict(list)
        for station in stations:
            self.cells[_cell(station.lat, station.lon)].append(station)

    def along_route(self, coordinates, total_miles: float, corridor_miles: float) -> list[Candidate]:
        best = {}
        for mile, lat, lon in resample_route(coordinates, total_miles):
            for station in self._near(lat, lon, corridor_miles):
                detour = haversine_miles(lat, lon, station.lat, station.lon)
                if detour > corridor_miles:
                    continue
                current = best.get(station.id)
                if current is None or detour < current[0]:
                    best[station.id] = (detour, mile, station)

        collapsed = {}
        for detour, mile, station in best.values():
            # Stops that geocode to the same spot: keep the cheaper price.
            key = (round(station.lat, 2), round(station.lon, 2))
            current = collapsed.get(key)
            if current is None or station.price < current.station.price:
                collapsed[key] = Candidate(mile, station.price, detour, station)
        return list(collapsed.values())

    def _near(self, lat: float, lon: float, miles: float):
        latitude_window = miles / 69.0
        longitude_window = miles / max(40.0, 69.0 * math.cos(math.radians(lat)))
        lat_cells = range(
            int((lat - latitude_window) // CELL_DEGREES),
            int((lat + latitude_window) // CELL_DEGREES) + 1,
        )
        lon_cells = range(
            int((lon - longitude_window) // CELL_DEGREES),
            int((lon + longitude_window) // CELL_DEGREES) + 1,
        )
        found = []
        for lat_key in lat_cells:
            for lon_key in lon_cells:
                found.extend(self.cells.get((lat_key, lon_key), ()))
        return found


def get_index() -> StationIndex:
    from routing.services.build_stations import OUTPUT_PATH, build_stations

    if not OUTPUT_PATH.exists():
        build_stations()
    mtime = OUTPUT_PATH.stat().st_mtime
    if _STATE["index"] is not None and _STATE["mtime"] == mtime:
        return _STATE["index"]
    with _LOCK:
        mtime = OUTPUT_PATH.stat().st_mtime
        if _STATE["index"] is not None and _STATE["mtime"] == mtime:
            return _STATE["index"]
        payload = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        stations = [
            Station(
                id=row["id"],
                name=row["name"],
                address=row["address"],
                city=row["city"],
                state=row["state"],
                price=float(row["price"]),
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                location_source=row.get("location_source", "city-center"),
            )
            for row in payload["stations"]
        ]
        _STATE["index"] = StationIndex(stations)
        _STATE["meta"] = payload
        _STATE["mtime"] = mtime
        return _STATE["index"]


def station_stats() -> dict:
    get_index()
    meta = _STATE["meta"] or {}
    return {
        "count": meta.get("station_count", 0),
        "geocoded": meta.get("geocoded", 0),
        "city_center": meta.get("city_center", 0),
    }


def _cell(lat: float, lon: float):
    return (int(lat // CELL_DEGREES), int(lon // CELL_DEGREES))
