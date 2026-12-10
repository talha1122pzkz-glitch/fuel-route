"""Turn a user's place text into a point inside the United States.

City and state lookups use a local city file, so a normal request does not call a
geocoder. A street address falls back to the public ArcGIS geocoder once, then
the result is saved on disk.
"""

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from routing.services.constants import USER_AGENT
from routing.services.geo import is_in_united_states

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ADDRESS_CACHE = DATA_DIR / "address_cache.json"
_LOCK = threading.Lock()
_CITIES = None

STATE_NAMES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}
STATE_CODES = set(STATE_NAMES.values())
CANADA = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}

# Spreadsheet spellings that are not the city name in the local city file.
CITY_ALIASES = {
    ("brookpark", "OH"): ("brook park", "OH"),
    ("elizabethport", "NJ"): ("elizabeth", "NJ"),
}

# Towns that appear in the fuel file but not in the city table.
EXTRA_CITIES = (
    ("Evergreen", "AL", 31.4346, -86.9547),
    ("Henrico", "VA", 37.5131, -77.3325),
    ("Port Wentworth", "GA", 32.1491, -81.1634),
    ("University Park", "IL", 41.4423, -87.7156),
)

WHOLE_ALIASES = {
    "nyc": ("new york", "NY"),
    "new york city": ("new york", "NY"),
    "la": ("los angeles", "CA"),
    "sf": ("san francisco", "CA"),
    "dc": ("washington", "DC"),
    "washington dc": ("washington", "DC"),
    "nola": ("new orleans", "LA"),
    "philly": ("philadelphia", "PA"),
}

COORDINATES = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class LocationError(Exception):
    pass


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    latitude: float
    longitude: float
    source: str
    network_calls: int = 0


def norm_city(value: str) -> str:
    text = value.lower().replace(".", "").replace("'", "")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\bsaint\b", "st", text)
    text = re.sub(r"\bft\b", "fort", text)
    return text


def norm_state(value: str) -> str:
    text = value.lower().replace(".", "")
    text = re.sub(r"\s+", " ", text).strip()
    if text in CANADA or text.upper() in CANADA:
        raise LocationError("Start and finish both need to be inside the United States.")
    if len(text) == 2:
        code = text.upper()
        if code in STATE_CODES:
            return code
        raise LocationError(f"'{value.strip()}' is not a US state.")
    if text in STATE_NAMES:
        return STATE_NAMES[text]
    raise LocationError(f"'{value.strip()}' is not a US state.")


def city_coordinate(city: str, state: str):
    found = lookup_city_state(norm_city(city), norm_state(state))
    if found is None:
        return None
    return found.latitude, found.longitude


def locate(text: str) -> Location:
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        raise LocationError("Enter both a start and a finish inside the United States.")
    if len(cleaned) > 160:
        raise LocationError("That location text is too long.")

    coordinates = _from_coordinates(cleaned)
    if coordinates is not None:
        return coordinates

    alias = WHOLE_ALIASES.get(norm_city(cleaned))
    if alias is not None:
        found = lookup_city_state(alias[0], alias[1], query=cleaned)
        if found is not None:
            return found

    city, state, ambiguous = _split_place(cleaned)
    if ambiguous:
        raise LocationError(ambiguous)
    if city is not None:
        found = lookup_city_state(city, state, query=cleaned)
        if found is not None:
            return found
        if any(character.isdigit() for character in cleaned):
            return _locate_address(cleaned)
        raise LocationError(
            f"Could not find '{cleaned}' in the United States. "
            f"Use a city and state, such as Chicago, IL, or latitude, longitude."
        )
    if any(character.isdigit() for character in cleaned):
        return _locate_address(cleaned)
    raise LocationError(
        "Use a city and state, such as Chicago, IL, or a latitude, longitude pair inside the United States."
    )


def lookup_city_state(city: str, state: str, query: str = "") -> Location | None:
    key = CITY_ALIASES.get((city, state), (city, state))
    match = _city_index().get(key)
    if match is None:
        return None
    name, code, lat, lon = match
    return Location(
        query=query or f"{name}, {code}",
        label=f"{name}, {code}",
        latitude=lat,
        longitude=lon,
        source="city",
    )


def _city_index():
    global _CITIES
    if _CITIES is not None:
        return _CITIES
    with _LOCK:
        if _CITIES is not None:
            return _CITIES
        index = {}
        for name, code, lat, lon in EXTRA_CITIES:
            index[(norm_city(name), code)] = (name, code, lat, lon)
        with (DATA_DIR / "us_cities.csv").open(newline="", encoding="utf-8") as handle:
            import csv

            for row in csv.DictReader(handle):
                code = row["STATE_CODE"].strip().upper()
                name = row["CITY"].strip()
                key = (norm_city(name), code)
                if key in index:
                    continue
                index[key] = (name, code, float(row["LATITUDE"]), float(row["LONGITUDE"]))
        _CITIES = index
        return _CITIES


def _from_coordinates(text: str) -> Location | None:
    match = COORDINATES.match(text)
    if match is None:
        return None
    latitude = float(match.group(1))
    longitude = float(match.group(2))
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise LocationError("Coordinates must be written as latitude, longitude.")
    if not is_in_united_states(latitude, longitude):
        raise LocationError("That point is outside the United States.")
    return Location(
        query=text,
        label=f"{latitude:.4f}, {longitude:.4f}",
        latitude=latitude,
        longitude=longitude,
        source="coordinates",
    )


def _split_place(text: str):
    """Return (city_norm, state_code, ambiguous_message)."""
    if "," in text:
        city_text, state_text = text.split(",", 1)
        try:
            state = norm_state(state_text)
        except LocationError:
            raise
        city = norm_city(city_text)
        if not city:
            raise LocationError("Enter a city as well as a state.")
        return city, state, None

    normalized = norm_city(text)
    for state_name in sorted(STATE_NAMES, key=len, reverse=True):
        suffix = " " + state_name
        if normalized.endswith(suffix):
            city = normalized[: -len(suffix)].strip()
            if city:
                return city, STATE_NAMES[state_name], None
    parts = normalized.split()
    if len(parts) >= 2 and parts[-1].upper() in STATE_CODES:
        return " ".join(parts[:-1]), parts[-1].upper(), None
    if len(parts) >= 2 and parts[-1].upper() in CANADA:
        raise LocationError("Start and finish both need to be inside the United States.")

    matches = [item for key, item in _city_index().items() if key[0] == normalized]
    if len(matches) == 1:
        return norm_city(matches[0][0]), matches[0][1], None
    if len(matches) > 1:
        options = ", ".join(f"{name}, {code}" for name, code, _lat, _lon in matches[:8])
        return None, None, f"'{text}' is in more than one state. Add the state, for example {options}."
    return None, None, None


def _locate_address(text: str) -> Location:
    cache = _read_address_cache()
    key = norm_city(text)
    saved = cache.get(key)
    if saved:
        return Location(
            query=text,
            label=saved["label"],
            latitude=saved["lat"],
            longitude=saved["lon"],
            source="address",
            network_calls=0,
        )

    params = urlencode(
        {
            "SingleLine": text,
            "f": "json",
            "countryCode": "USA",
            "maxLocations": 1,
        }
    )
    url = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates?" + params
    from urllib.request import Request

    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode())
    except Exception as exc:
        raise LocationError(
            "That address could not be located. Use a city and state, such as Chicago, IL."
        ) from exc

    candidates = payload.get("candidates") or []
    if not candidates or candidates[0].get("score", 0) < 85:
        raise LocationError(
            f"Could not find '{text}' in the United States. Use a city and state, such as Chicago, IL."
        )
    location = candidates[0]["location"]
    latitude = float(location["y"])
    longitude = float(location["x"])
    if not is_in_united_states(latitude, longitude):
        raise LocationError("That address is outside the United States.")
    label = candidates[0].get("address") or text
    _write_address_cache(key, {"label": label, "lat": latitude, "lon": longitude})
    return Location(
        query=text,
        label=label,
        latitude=latitude,
        longitude=longitude,
        source="address",
        network_calls=1,
    )


def _read_address_cache():
    if not ADDRESS_CACHE.exists():
        return {}
    try:
        return json.loads(ADDRESS_CACHE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _write_address_cache(key, value):
    with _LOCK:
        cache = _read_address_cache()
        cache[key] = value
        ADDRESS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        temporary = ADDRESS_CACHE.with_suffix(".tmp")
        temporary.write_text(json.dumps(cache), encoding="utf-8")
        temporary.replace(ADDRESS_CACHE)
