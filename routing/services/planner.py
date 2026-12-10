"""Plan one drive and the fuel stops along it.

A city-to-city request geocodes locally and calls the routing service once.
The same trip is cached for an hour, so a repeat request makes no external calls.
"""

import copy
import uuid

from django.core.cache import cache

from routing.services.constants import (
    CORRIDOR_MILES,
    MAX_RANGE_MILES,
    MILES_PER_GALLON,
    TANK_GALLONS,
    WIDE_CORRIDOR_MILES,
)
from routing.services.geo import downsample, haversine_miles
from routing.services.locations import locate
from routing.services.optimize import plan_fuel_stops
from routing.services.osrm import driving_route
from routing.services.stations import get_index, station_stats

ASSUMPTIONS = [
    "The vehicle starts with a full 50-gallon tank, which is 500 miles at 10 miles per gallon. Fuel already in the tank is not charged again.",
    "Each truck stop uses the lowest retail price listed for that stop in the fuel spreadsheet.",
    "A stop has to be near the driving route. The short detour from the highway to the pump is not added to the mileage.",
    "The road geometry comes from one OSRM request. OSRM is a free OpenStreetMap routing service and does not need an API key.",
    "If the next stop is more expensive, the tank is filled. If the next stop is cheaper or the same price, only enough fuel is bought to reach it.",
]


def plan_route(start_text: str, finish_text: str) -> dict:
    start = locate(start_text)
    finish = locate(finish_text)
    if haversine_miles(start.latitude, start.longitude, finish.latitude, finish.longitude) < 1:
        from routing.services.locations import LocationError

        raise LocationError("Start and finish are too close. Choose two different places.")

    stats = station_stats()
    cache_key = (
        f"fuel-v2:{stats['geocoded']}:{stats['count']}:"
        f"{start.latitude:.3f},{start.longitude:.3f}:"
        f"{finish.latitude:.3f},{finish.longitude:.3f}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        payload = copy.deepcopy(cached)
        payload["cached"] = True
        payload["external_calls"] = {"routing": 0, "geocoding": 0}
        return payload

    route = driving_route(start.latitude, start.longitude, finish.latitude, finish.longitude)
    index = get_index()
    plan = None
    radius = CORRIDOR_MILES
    for radius in (CORRIDOR_MILES, WIDE_CORRIDOR_MILES):
        candidates = index.along_route(route["coordinates"], route["distance_miles"], radius)
        plan = plan_fuel_stops(candidates, route["distance_miles"])
        if plan["feasible"]:
            break

    payload = _payload(start, finish, route, plan, radius)
    cache.set(cache_key, payload, 3600)
    cache.set(f"map:{payload['map_id']}", payload, 3600)
    return payload


def _payload(start, finish, route, plan, radius) -> dict:
    stops = []
    total_cost = 0.0
    for index, stop in enumerate(plan["stops"], start=1):
        station = stop["candidate"].station
        gallons = round(stop["gallons"], 3)
        price = round(station.price, 6)
        cost = round(gallons * price + 1e-9, 2)
        total_cost += cost
        stops.append(
            {
                "stop_number": index,
                "truckstop_id": station.id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "latitude": round(station.lat, 5),
                "longitude": round(station.lon, 5),
                "price_per_gallon_usd": price,
                "mile_along_route": round(stop["mile"], 1),
                "distance_from_route_miles": round(stop["candidate"].detour_miles, 1),
                "gallons_purchased": gallons,
                "cost_usd": cost,
                "fuel_in_tank_after_stop_miles": round(stop["fuel_after_miles"], 1),
                "reason": stop["reason"],
                "location_source": station.location_source,
            }
        )
    total_cost = round(total_cost + 1e-9, 2)
    distance = round(route["distance_miles"], 1)
    if not plan["feasible"]:
        note = plan["message"]
        total_cost = None
    elif not stops:
        note = "No fuel stop is required. A full tank covers this trip, so the fuel cost is $0."
    else:
        note = (
            "Total cost is the fuel bought along the route. "
            "The vehicle started with a full tank, and that fuel is not charged again."
        )

    return {
        "feasible": plan["feasible"],
        "cached": False,
        "note": note,
        "start": _place(start),
        "finish": _place(finish),
        "distance_miles": distance,
        "duration_minutes": round(route["duration_minutes"], 1),
        "duration_text": _duration(route["duration_minutes"]),
        "search_radius_miles": radius,
        "vehicle": {
            "max_range_miles": MAX_RANGE_MILES,
            "miles_per_gallon": MILES_PER_GALLON,
            "tank_gallons": TANK_GALLONS,
            "starting_tank": "full",
            "starting_fuel_miles": MAX_RANGE_MILES,
        },
        "assumptions": ASSUMPTIONS,
        "fuel_stops": stops,
        "gallons_consumed": round(distance / MILES_PER_GALLON, 3),
        "gallons_purchased": round(sum(stop["gallons_purchased"] for stop in stops), 3),
        "total_fuel_cost_usd": total_cost,
        "fuel_left_at_finish_miles": None
        if plan["fuel_left_miles"] is None
        else round(plan["fuel_left_miles"], 1),
        "fuel_plan_error": None if plan["feasible"] else plan["message"],
        "external_calls": {
            "routing": route["calls"],
            "geocoding": start.network_calls + finish.network_calls,
        },
        "routing_provider": route["provider"],
        "map_id": uuid.uuid4().hex[:12],
        "route": {"type": "LineString", "coordinates": downsample(route["coordinates"])},
    }


def _place(location) -> dict:
    return {
        "input": location.query,
        "label": location.label,
        "latitude": round(location.latitude, 5),
        "longitude": round(location.longitude, 5),
    }


def _duration(minutes: float) -> str:
    whole = int(round(minutes))
    hours, mins = divmod(whole, 60)
    if hours:
        return f"{hours} hr {mins} min"
    return f"{mins} min"
