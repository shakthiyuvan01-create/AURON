"""Weather for any city, with real numbers.

Uses Open-Meteo (free, no key): its geocoder turns the city into
coordinates, then one forecast call gives the current conditions and the
next few days. If the internet lookup fails, AURON opens a forecast page
instead so the user still sees something.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, datetime, timedelta
from functools import lru_cache

_TIMEOUT = 10
_HEADERS = {"User-Agent": "AURON-desktop-assistant"}

# WMO weather codes, as Open-Meteo reports them.
_CONDITIONS = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "foggy", 48: "foggy with frost",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers",
    85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with heavy hail",
}


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class WeatherError(Exception):
    pass


def _get(url: str, params: dict) -> dict:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    try:
        from core.tls import context
        ssl_ctx = context()
    except Exception:
        ssl_ctx = None
    req = urllib.request.Request(full, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=_TIMEOUT, context=ssl_ctx) as resp:
        return json.loads(resp.read().decode("utf-8"))


@lru_cache(maxsize=64)
def locate(city: str) -> tuple[str, float, float]:
    """City name -> (display name, latitude, longitude)."""
    data = _get("https://geocoding-api.open-meteo.com/v1/search",
                {"name": city, "count": 1, "language": "en", "format": "json"})
    hits = data.get("results") or []
    if not hits:
        # "Kothagudem, Telangana" style names: retry with the first part only.
        head = city.split(",")[0].strip()
        if head and head != city:
            return locate(head)
        raise WeatherError(f"I couldn't find a place called {city}.")
    hit = hits[0]
    name = ", ".join(p for p in (hit.get("name"), hit.get("admin1"), hit.get("country")) if p)
    return name, float(hit["latitude"]), float(hit["longitude"])


def forecast(city: str, days: int = 3) -> dict:
    name, lat, lon = locate(city.strip())
    data = _get("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": max(1, min(days, 7)),
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    })
    data["place"] = name
    return data


def _condition(code) -> str:
    try:
        return _CONDITIONS.get(int(code), "mixed conditions")
    except (TypeError, ValueError):
        return "mixed conditions"


def current_summary(city: str) -> str:
    """Short phrase for briefings, such as '28°C and partly cloudy'."""
    now = forecast(city, days=1)["current"]
    return f"{round(now['temperature_2m'])}°C and {_condition(now['weather_code'])}"


def _day_index(when: str, daily_dates: list[str]) -> int | None:
    """Which forecast day the user asked about, or None for 'now'."""
    w = (when or "").strip().lower()
    if w in ("", "now", "today", "currently", "right now"):
        return None
    target = None
    if w == "tomorrow":
        target = date.today() + timedelta(days=1)
    elif w in ("day after tomorrow", "the day after tomorrow"):
        target = date.today() + timedelta(days=2)
    elif w in _WEEKDAYS:
        target = date.today() + timedelta(days=(_WEEKDAYS.index(w) - date.today().weekday()) % 7)
    else:
        try:
            target = datetime.strptime(w, "%Y-%m-%d").date()
        except ValueError:
            target = None
    if target is None:
        return None
    iso = target.isoformat()
    return daily_dates.index(iso) if iso in daily_dates else -1


def report(city: str, when: str = "today") -> str:
    data = forecast(city, days=7)
    place, now, daily = data["place"], data["current"], data["daily"]
    idx = _day_index(when, daily["time"])
    if idx == -1:
        return f"I only have the forecast for the next seven days in {place}."
    if idx is None:
        text = (f"In {place} it's {round(now['temperature_2m'])}°C and {_condition(now['weather_code'])}, "
                f"feels like {round(now['apparent_temperature'])}°C, humidity {now['relative_humidity_2m']}%, "
                f"wind {round(now['wind_speed_10m'])} km/h.")
        idx, label = 0, "Today"
    else:
        text, label = "", ("Tomorrow" if idx == 1 else
                           datetime.fromisoformat(daily["time"][idx]).strftime("%A"))
    high, low = round(daily["temperature_2m_max"][idx]), round(daily["temperature_2m_min"][idx])
    rain = daily.get("precipitation_probability_max", [None] * (idx + 1))[idx]
    day = f"{label} in {place}: {_condition(daily['weather_code'][idx])}, high {high}°C, low {low}°C"
    day += f", {rain}% chance of rain." if rain is not None else "."
    return f"{text} {day}".strip() if text else day


def weather_action(parameters: dict | None = None, player=None, session_memory=None) -> str:
    args = parameters or {}
    city = str(args.get("city") or "").strip()
    if not city:
        return "Which city should I check the weather for?"
    when = str(args.get("time") or "today")
    try:
        message = report(city, when)
    except WeatherError as e:
        message = str(e)
    except Exception:
        # Offline or the service is down: show a forecast page instead.
        webbrowser.open(f"https://www.google.com/search?q={urllib.parse.quote_plus(f'weather in {city} {when}')}")
        message = f"Showing the weather for {city}, {when}."
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"AURON: {message}")
        except Exception:
            pass
    if session_memory is not None:
        try:
            session_memory.set_last_search(query=f"weather {city} {when}", response=message)
        except Exception:
            pass
    return message


TOOL = {
    "name": "weather_report",
    "description": "Current weather and forecast (up to 7 days) for a city, with temperatures and rain chance.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {"type": "STRING", "description": "City name"},
            "time": {"type": "STRING", "description": "today, tomorrow, a weekday, or YYYY-MM-DD (optional)"},
        },
        "required": ["city"],
    },
    "handler": weather_action,
}
