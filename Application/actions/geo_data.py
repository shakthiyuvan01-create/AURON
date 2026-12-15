"""Place and live-map data for AURON's globe, from free public services.

  * places          OpenStreetMap Nominatim
  * driving routes  OSRM demo server
  * nearby places   OpenStreetMap Overpass API
  * the ISS         wheretheiss.at
  * earthquakes     USGS feed (last 24 hours)
  * aircraft        OpenSky Network
  * rain radar      RainViewer

Each function returns plain dicts/lists and raises GeoError with a sentence
AURON can say when a lookup fails.
"""
from __future__ import annotations

import math
import threading
from functools import lru_cache

import requests

_HEADERS = {"User-Agent": "AURON-desktop-assistant/1.0 (globe)"}
_EARTH_KM = 6371.0
_CRUISE_KMH = 820
_TAXI_AND_CLIMB_MIN = 30

_nominatim_lock = threading.Lock()  # Nominatim asks for one request at a time


class GeoError(RuntimeError):
    pass


def _json(url: str, *, params=None, timeout=12, method="GET", data=None):
    try:
        r = requests.request(method, url, params=params, data=data, headers=_HEADERS, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as exc:
        raise GeoError(f"the map service didn't answer ({exc.__class__.__name__})") from exc
    except ValueError as exc:
        raise GeoError("the map service sent back something I couldn't read") from exc


def _duration(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m} min" if h else f"{m} min"


# -- places ------------------------------------------------------------------

@lru_cache(maxsize=256)
def find_place(name: str) -> dict:
    """{"name", "short", "lat", "lon"} for a place name."""
    query = " ".join((name or "").split())
    if not query:
        raise GeoError("I need a place name")
    with _nominatim_lock:
        hits = _json("https://nominatim.openstreetmap.org/search",
                     params={"q": query, "format": "jsonv2", "limit": 1})
    if not hits:
        raise GeoError(f"I couldn't find a place called {query}")
    hit = hits[0]
    full = hit.get("display_name") or query
    place = {"name": full, "short": full.split(",")[0].strip(),
             "lat": float(hit["lat"]), "lon": float(hit["lon"]),
             "kind": str(hit.get("addresstype") or hit.get("type") or "")}
    try:  # south, north, west, east: lets the globe zoom to the place's size
        place["bbox"] = [float(v) for v in hit.get("boundingbox") or []][:4] or None
    except (TypeError, ValueError):
        place["bbox"] = None
    return place


def distance_km(a: dict, b: dict) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * _EARTH_KM * math.asin(math.sqrt(h))


def midpoint(a: dict, b: dict) -> dict:
    """Halfway along the great circle between a and b."""
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    x = math.cos(la1) * math.cos(lo1) + math.cos(la2) * math.cos(lo2)
    y = math.cos(la1) * math.sin(lo1) + math.cos(la2) * math.sin(lo2)
    z = math.sin(la1) + math.sin(la2)
    return {"lat": math.degrees(math.atan2(z, math.hypot(x, y))), "lon": math.degrees(math.atan2(y, x))}


def flight_route(origin: str, destination: str) -> dict:
    a, b = find_place(origin), find_place(destination)
    km = distance_km(a, b)
    minutes = km / _CRUISE_KMH * 60 + _TAXI_AND_CLIMB_MIN
    return {"a": a, "b": b, "mid": midpoint(a, b), "km": km, "time": _duration(minutes)}


def driving_route(origin: str, destination: str) -> dict:
    a, b = find_place(origin), find_place(destination)
    data = _json(f"https://router.project-osrm.org/route/v1/driving/{a['lon']},{a['lat']};{b['lon']},{b['lat']}",
                 params={"overview": "simplified", "geometries": "geojson"}, timeout=20)
    routes = data.get("routes") or []
    if not routes:
        raise GeoError(f"there's no road route from {a['short']} to {b['short']}")
    best = routes[0]
    path = [[lat, lon] for lon, lat in best["geometry"]["coordinates"]]
    return {"from": a["short"], "to": b["short"], "km": best["distance"] / 1000,
            "time": _duration(best["duration"] / 60), "path": path}


_OSM_TAGS = {
    "restaurant": ("amenity", "restaurant"), "restaurants": ("amenity", "restaurant"),
    "cafe": ("amenity", "cafe"), "cafes": ("amenity", "cafe"), "coffee": ("amenity", "cafe"),
    "hospital": ("amenity", "hospital"), "hospitals": ("amenity", "hospital"),
    "pharmacy": ("amenity", "pharmacy"), "atm": ("amenity", "atm"), "bank": ("amenity", "bank"),
    "fuel": ("amenity", "fuel"), "petrol": ("amenity", "fuel"), "gas station": ("amenity", "fuel"),
    "hotel": ("tourism", "hotel"), "hotels": ("tourism", "hotel"),
    "park": ("leisure", "park"), "parks": ("leisure", "park"),
    "supermarket": ("shop", "supermarket"), "school": ("amenity", "school"),
}


_OVERPASS_SERVERS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)


def nearby(what: str, around: str, radius_m: int = 2000, limit: int = 25) -> tuple[dict, list[dict]]:
    center = find_place(around)
    key, value = _OSM_TAGS.get(what.strip().lower(), ("amenity", what.strip().lower().rstrip("s")))
    query = (f'[out:json][timeout:40];nwr["{key}"="{value}"]'
             f'(around:{radius_m},{center["lat"]},{center["lon"]});out center {limit};')
    data, last_error = None, None
    for server in _OVERPASS_SERVERS:  # the public servers are often busy; try the next one
        try:
            data = _json(server, method="POST", data={"data": query}, timeout=45)
            break
        except GeoError as exc:
            last_error = exc
    if data is None:
        raise last_error or GeoError("the places service is busy")
    found = []
    for el in data.get("elements", []):
        name = (el.get("tags") or {}).get("name")
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if name and lat is not None:
            found.append({"name": name, "lat": lat, "lon": lon})
    return center, found


# -- live feeds --------------------------------------------------------------

def iss_now() -> dict:
    d = _json("https://api.wheretheiss.at/v1/satellites/25544", timeout=8)
    return {"lat": float(d["latitude"]), "lon": float(d["longitude"]), "alt_km": float(d.get("altitude", 420))}


def earthquakes(min_magnitude: float = 2.5) -> list[dict]:
    feed = _json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson", timeout=15)
    quakes = []
    for f in feed.get("features", []):
        mag = (f.get("properties") or {}).get("mag")
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if mag is None or mag < min_magnitude or len(coords) < 2:
            continue
        quakes.append({"mag": float(mag), "place": f["properties"].get("place") or "unknown",
                       "lat": coords[1], "lon": coords[0]})
    return quakes


def aircraft(around: str | None = None, box_deg: float = 4.0) -> tuple[dict | None, list[dict]]:
    params, center = {}, None
    if around:
        center = find_place(around)
        params = {"lamin": center["lat"] - box_deg, "lamax": center["lat"] + box_deg,
                  "lomin": center["lon"] - box_deg, "lomax": center["lon"] + box_deg}
    data = _json("https://opensky-network.org/api/states/all", params=params, timeout=20)
    planes = []
    for s in data.get("states") or []:
        lon, lat = s[5], s[6]
        if lat is None or lon is None or s[8]:  # s[8]: on the ground
            continue
        planes.append({"callsign": (s[1] or "").strip(), "country": s[2], "lat": lat, "lon": lon,
                       "alt_m": s[7] or 0})
    return center, planes[:1500]


def radar_tiles() -> str:
    """A Leaflet tile URL for the newest RainViewer radar frame."""
    d = _json("https://api.rainviewer.com/public/weather-maps.json", timeout=10)
    frames = (d.get("radar") or {}).get("past") or []
    if not frames:
        raise GeoError("no radar picture is available right now")
    host = d.get("host", "https://tilecache.rainviewer.com")
    return f"{host}{frames[-1]['path']}/256/{{z}}/{{x}}/{{y}}/2/1_1.png"
