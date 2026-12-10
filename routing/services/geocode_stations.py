"""Geocode every US truck stop once and store the coordinates locally.

The running API does not call this. It only reads stations.json.
"""

import csv
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from routing.services.build_stations import CACHE_PATH, FUEL_CSV, build_stations
from routing.services.constants import USER_AGENT
from routing.services.locations import STATE_CODES

WORKERS = 4


def main():
    rows = _unique_rows()
    cache = _load_cache()
    pending = [row for row in rows if row["id"] not in cache]
    print(f"unique US stops {len(rows)} already cached {len(cache)} to geocode {len(pending)}", flush=True)
    if not pending:
        build_stations()
        return

    done = 0
    matched = 0
    missed = 0
    failed = 0
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(_geocode, row) for row in pending]
        for future in as_completed(futures):
            station_id, payload = future.result()
            with lock:
                done += 1
                if payload is None:
                    failed += 1
                else:
                    cache[station_id] = payload
                    if payload.get("miss"):
                        missed += 1
                    else:
                        matched += 1
                if done % 50 == 0:
                    _save_cache(cache)
                    print(
                        f"saved {done}/{len(pending)} matched {matched} missed {missed} failed {failed}",
                        flush=True,
                    )
    _save_cache(cache)
    print(f"finished matched {matched} missed {missed} network-failed {failed}", flush=True)
    build_stations()


def _unique_rows():
    best = {}
    with FUEL_CSV.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            state = row["State"].strip().upper()
            if state not in STATE_CODES:
                continue
            station_id = row["OPIS Truckstop ID"].strip()
            if station_id in best:
                continue
            best[station_id] = {
                "id": station_id,
                "address": row["Address"],
                "city": row["City"],
                "state": state,
            }
    return list(best.values())


def _geocode(row):
    query = _query(row)
    url = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates?" + urlencode(
        {"SingleLine": query, "f": "json", "countryCode": "USA", "maxLocations": 1}
    )
    request = Request(url, headers={"User-Agent": USER_AGENT})
    payload = None
    for attempt in range(4):
        try:
            with urlopen(request, timeout=25) as response:
                payload = json.loads(response.read().decode())
            break
        except (URLError, TimeoutError, json.JSONDecodeError):
            if attempt == 3:
                return row["id"], None
            time.sleep(1.5 * (attempt + 1))
    time.sleep(0.15)
    candidates = payload.get("candidates") or []
    if not candidates:
        return row["id"], {"miss": True}
    candidate = candidates[0]
    location = candidate.get("location") or {}
    if "y" not in location or "x" not in location:
        return row["id"], {"miss": True}
    return row["id"], {
        "lat": location["y"],
        "lon": location["x"],
        "score": candidate.get("score") or 0,
    }


def _query(row):
    address = row["address"].replace("&", " ").replace(",", " ").replace("/", " ")
    address = " ".join(address.split())
    city = " ".join(row["city"].split())
    return f"{address}, {city}, {row['state']}"


def _load_cache():
    if not CACHE_PATH.exists():
        return {}
    return json.loads(CACHE_PATH.read_text(encoding="utf-8"))


def _save_cache(cache):
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = CACHE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
    temporary.replace(CACHE_PATH)


if __name__ == "__main__":
    main()
