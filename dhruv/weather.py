"""Current temperature from open-meteo.com (free, no key). Only used if WEATHER_CITY is set."""

from __future__ import annotations

import time

import httpx

CACHE_SECONDS = 900
_CONDITIONS = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
    51: "Drizzle", 53: "Drizzle", 55: "Drizzle", 61: "Rain", 63: "Rain", 65: "Heavy rain",
    71: "Snow", 73: "Snow", 75: "Heavy snow", 80: "Showers", 81: "Showers", 82: "Heavy showers",
    95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm",
}  # fmt: skip
_cache: dict[tuple[str, str], tuple[float, dict]] = {}


async def current_weather(city: str, unit: str = "auto") -> dict | None:
    """None if the city is unknown or the service can't be reached."""
    cached = _cache.get((city, unit))
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    wanted = unit
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            found = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1}
            )
            place = found.raise_for_status().json()["results"][0]
            if unit == "auto":
                unit = "fahrenheit" if place.get("country_code") == "US" else "celsius"
            forecast = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": place["latitude"],
                    "longitude": place["longitude"],
                    "current": "temperature_2m,weather_code",
                    "temperature_unit": unit,
                },
            )
            current = forecast.raise_for_status().json()["current"]
        weather = {
            "city": city,
            "temperature": round(current["temperature_2m"]),
            "unit": unit[0].upper(),
            "condition": _CONDITIONS.get(current["weather_code"], ""),
        }
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        return None
    _cache[city, wanted] = (time.monotonic(), weather)
    return weather
