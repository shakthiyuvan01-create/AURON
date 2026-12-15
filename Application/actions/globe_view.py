"""The `globe_view` tool: places, routes and live maps in AURON's globe window."""
from __future__ import annotations

from actions import geo_data as geo


def _window():
    from core.globe_window import GlobeWindow
    win = GlobeWindow.instance()
    win.open()
    return win


def _float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def globe_view(parameters: dict | None = None, player=None) -> str:
    args = parameters or {}
    action = str(args.get("action") or "open").strip().lower()
    place = str(args.get("location") or args.get("origin") or "").strip()
    dest = str(args.get("destination") or "").strip()

    try:
        if action == "close":
            from core.globe_window import GlobeWindow
            if GlobeWindow._instance is not None:
                GlobeWindow._instance.close_globe()
            return "Closed the globe."

        if action in ("open", "show") and not place:
            _window()
            return "Opened the globe."

        if action in ("open", "show", "location"):
            if not place:
                return "Which place should I show?"
            p = geo.find_place(place)
            _window().call("place", p)
            return f"Showing {p['short']} on the globe."

        if action == "flight_route":
            if not (place and dest):
                return "Tell me where the flight starts and ends."
            r = geo.flight_route(place, dest)
            _window().call("flightRoute", r)
            return (f"{r['a']['short']} to {r['b']['short']} is {r['km']:,.0f} km as the crow flies, "
                    f"about {r['time']} by plane.")

        if action == "driving_route":
            if not (place and dest):
                return "Tell me where the drive starts and ends."
            r = geo.driving_route(place, dest)
            _window().call("drivingRoute", r)
            return f"{r['from']} to {r['to']} is {r['km']:,.0f} km by road, about {r['time']}."

        if action == "iss":
            pos = geo.iss_now()
            _window().call("iss", {**pos, "focus": True})
            return f"The space station is over {pos['lat']:.1f}, {pos['lon']:.1f} right now."

        if action == "earthquakes":
            quakes = geo.earthquakes(_float(args.get("min_magnitude"), 2.5))
            _window().call("quakes", quakes)
            if not quakes:
                return "No earthquakes that size in the last day."
            top = max(quakes, key=lambda q: q["mag"])
            return f"{len(quakes)} earthquakes in the last day. The largest was M{top['mag']:.1f}, {top['place']}."

        if action == "nearby":
            if not place:
                return "Near which place?"
            what = str(args.get("query") or "restaurants")
            center, found = geo.nearby(what, place)
            _window().call("nearby", center, found, what)
            names = ", ".join(p["name"] for p in found[:5])
            return f"Found {len(found)} {what} near {center['short']}" + (f": {names}." if names else ".")

        if action == "flights":
            center, planes = geo.aircraft(place or None)
            _window().call("flights", planes, center and {**center, "name": center["short"]})
            return f"{len(planes)} aircraft in the air" + (f" around {center['short']}." if center else " worldwide.")

        if action == "weather_radar":
            on = str(args.get("enable", "true")).lower() not in ("false", "0", "off", "no")
            _window().call("radar", geo.radar_tiles() if on else None)
            return "Rain radar is on." if on else "Rain radar is off."

        return f"I don't know the globe action '{action}'."
    except geo.GeoError as exc:
        return f"I couldn't do that: {exc}."
    except RuntimeError as exc:
        return f"The globe isn't available: {exc}."


TOOL = {
    "name": "globe_view",
    "description": (
        "Interactive 3D Earth globe and maps: show a place, flight route or driving "
        "route between cities, live ISS position, recent earthquakes, nearby places, "
        "live flights over an area, or weather radar."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "open | close | location | flight_route | driving_route | iss | earthquakes | nearby | flights | weather_radar"},
            "location": {"type": "STRING", "description": "Place name; the origin for routes"},
            "destination": {"type": "STRING", "description": "Destination for flight_route or driving_route"},
            "query": {"type": "STRING", "description": "What to find for nearby, e.g. cafes"},
            "min_magnitude": {"type": "NUMBER", "description": "Minimum magnitude for earthquakes"},
        },
        "required": ["action"],
    },
    "handler": globe_view,
}
