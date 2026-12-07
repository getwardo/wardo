"""Weather forecast: Open-Meteo (free, no key; only the city name leaves the server)."""
import logging
from datetime import date, timedelta

import httpx

from ... import clock
from ...i18n import t
from ...settings import settings

log = logging.getLogger(__name__)

WMO = {0: "☀️", 1: "🌤", 2: "⛅", 3: "☁️", 45: "🌫", 48: "🌫", 51: "🌦", 53: "🌦", 55: "🌧", 61: "🌧", 63: "🌧",
       65: "🌧", 66: "🌧", 67: "🌧", 71: "🌨", 73: "🌨", 75: "❄️", 77: "🌨", 80: "🌦", 81: "🌧", 82: "⛈", 85: "🌨",
       86: "❄️", 95: "⛈", 96: "⛈", 99: "⛈"}


def forecast(city: str | None, day: date, days: int = 3) -> str | None:
    """"Weather in <city>: day icon min–max °C ..."; None if unknown (city not found, outage, too far ahead)."""
    if not city or (day - clock.today()).days > 14:
        return None
    try:
        name = city.split(",")[0].strip()
        geo = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                        params={"name": name, "count": 1, "language": settings.LANGUAGE}, timeout=10).json()
        g = (geo.get("results") or [None])[0]
        if not g:
            return None
        f = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": day.isoformat(), "end_date": (day + timedelta(days=days - 1)).isoformat()}).json()["daily"]
        out = []
        for i, d in enumerate(f["time"]):
            dd = date.fromisoformat(d)
            rain = f["precipitation_probability_max"][i]
            out.append(f"{clock.WEEKDAYS[dd.weekday()]} {WMO.get(f['weather_code'][i], '')} "
                       f"{round(f['temperature_2m_min'][i])}–{round(f['temperature_2m_max'][i])} °C"
                       + (t(", rain {rain} %", rain=rain) if rain and rain >= 30 else ""))
        return t("Weather in {city}: ", city=g["name"]) + " · ".join(out)
    except Exception as ex:
        log.warning("weather %s: %s", city, ex)
        return None
