"""Distance helpers. Coordinates coming from OSRM are longitude, latitude."""

import math


EARTH_RADIUS_MILES = 3958.7613


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def is_in_united_states(latitude: float, longitude: float) -> bool:
    if 24.4 <= latitude <= 49.5 and -125.0 <= longitude <= -66.5:
        return True
    if 51.0 <= latitude <= 71.6 and -170.0 <= longitude <= -129.0:
        return True
    if 18.8 <= latitude <= 22.3 and -160.3 <= longitude <= -154.7:
        return True
    if 17.8 <= latitude <= 18.6 and -67.3 <= longitude <= -65.2:
        return True
    return False


def downsample(coordinates: list[list[float]], max_points: int = 1000) -> list[list[float]]:
    """Keep the route shape, but cap how many points the API sends back."""
    if not coordinates:
        return []
    if len(coordinates) <= max_points:
        return [[round(lon, 5), round(lat, 5)] for lon, lat in coordinates]
    last = len(coordinates) - 1
    step = last / (max_points - 1)
    chosen = []
    seen = set()
    for index in range(max_points):
        point_index = min(last, int(round(index * step)))
        if point_index in seen:
            continue
        seen.add(point_index)
        lon, lat = coordinates[point_index]
        chosen.append([round(lon, 5), round(lat, 5)])
    end_lon, end_lat = coordinates[-1]
    end = [round(end_lon, 5), round(end_lat, 5)]
    if chosen[-1] != end:
        chosen.append(end)
    return chosen


def resample_route(coordinates: list[list[float]], total_miles: float, step_miles: float = 2.0):
    """Walk the road geometry and return (mile, latitude, longitude) about every two miles."""
    if len(coordinates) < 2 or total_miles <= 0:
        return []

    points = [(coordinates[0][1], coordinates[0][0])]
    cumulative = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(coordinates, coordinates[1:]):
        segment = haversine_miles(lat1, lon1, lat2, lon2)
        if segment <= 0:
            continue
        cumulative.append(cumulative[-1] + segment)
        points.append((lat2, lon2))

    raw_total = cumulative[-1]
    if raw_total <= 0:
        lat, lon = points[0]
        return [(0.0, lat, lon), (total_miles, lat, lon)]

    scale = total_miles / raw_total
    samples = [(0.0, points[0][0], points[0][1])]
    target = step_miles
    index = 1
    while target < total_miles and index < len(cumulative):
        raw_target = target / scale
        while index < len(cumulative) and cumulative[index] < raw_target:
            index += 1
        if index >= len(cumulative):
            break
        span = cumulative[index] - cumulative[index - 1]
        blend = 0.0 if span == 0 else (raw_target - cumulative[index - 1]) / span
        lat = points[index - 1][0] + blend * (points[index][0] - points[index - 1][0])
        lon = points[index - 1][1] + blend * (points[index][1] - points[index - 1][1])
        samples.append((target, lat, lon))
        target += step_miles

    samples.append((total_miles, points[-1][0], points[-1][1]))
    return samples
