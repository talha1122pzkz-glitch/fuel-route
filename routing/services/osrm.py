"""One driving-route request per trip.

OSRM is a free OpenStreetMap router. The public server does not need an API key.
A second host is used only when the first one fails.
"""

import json
from urllib.error import URLError
from urllib.request import Request, urlopen

from routing.services.constants import USER_AGENT

OSRM_SERVERS = (
    "https://router.project-osrm.org",
    "https://routing.openstreetmap.de/routed-car",
)


class RoutingError(Exception):
    pass


def driving_route(start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> dict:
    path = (
        f"/route/v1/driving/{start_lon:.6f},{start_lat:.6f};{end_lon:.6f},{end_lat:.6f}"
        "?overview=full&geometries=geojson&steps=false&alternatives=false"
    )
    last_error = "no response"
    for attempt, base in enumerate(OSRM_SERVERS, start=1):
        request = Request(base + path, headers={"User-Agent": USER_AGENT})
        try:
            with urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode())
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            continue
        routes = payload.get("routes") or []
        if payload.get("code") != "Ok" or not routes:
            last_error = payload.get("message") or payload.get("code") or "no route"
            continue
        route = routes[0]
        coordinates = (route.get("geometry") or {}).get("coordinates") or []
        if len(coordinates) < 2:
            last_error = "route geometry was empty"
            continue
        return {
            "distance_miles": route["distance"] / 1609.344,
            "duration_minutes": route["duration"] / 60.0,
            "coordinates": coordinates,
            "calls": attempt,
            "provider": base,
        }
    raise RoutingError(f"The driving-route service did not return a route ({last_error}).")
