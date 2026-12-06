"""Open-Meteo Previous Runs API: what the weather forecast said two days before each hour.

Using the `_previous_day2` variables means every value was issued at least ~48 hours before
the hour it describes, so it was available at the forecaster's issue time (10:00 on D-1).
Coverage starts around mid-January 2024. Licence: CC BY 4.0; free tier is non-commercial.
"""

from __future__ import annotations

import pandas as pd

from .. import config
from .http import get

URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
VARIABLES = ["temperature_2m", "shortwave_radiation", "cloud_cover"]
UNITS = {"temperature_2m": "degC", "shortwave_radiation": "W/m2", "cloud_cover": "%"}
SUFFIX = "_previous_day2"
CHUNK = pd.Timedelta(days=180)


def parse(payload, names: list[str], fetched_at) -> pd.DataFrame:
    locations = payload if isinstance(payload, list) else [payload]
    frames = []
    for name, loc in zip(names, locations, strict=True):
        h = loc["hourly"]
        ts = pd.to_datetime(h["time"]).tz_localize("UTC")
        for var in VARIABLES:
            frames.append(
                pd.DataFrame(
                    {
                        "ts_utc": ts,
                        "zone": "HU",
                        "series": f"{name}:{var}",
                        "value": pd.to_numeric(pd.Series(h[var + SUFFIX], dtype="object"), errors="coerce"),
                        "unit": UNITS[var],
                        "source": "open-meteo",
                        "fetched_at": fetched_at,
                    }
                )
            )
    return pd.concat(frames, ignore_index=True)


def fetch(start, end) -> pd.DataFrame:
    """Hourly forecast weather for all WEATHER_POINTS, dates [start, end] inclusive (UTC days)."""
    names = list(config.WEATHER_POINTS)
    lats = ",".join(str(config.WEATHER_POINTS[n][0]) for n in names)
    lons = ",".join(str(config.WEATHER_POINTS[n][1]) for n in names)
    start = pd.Timestamp(start).tz_convert("UTC").normalize()
    end = pd.Timestamp(end).tz_convert("UTC").normalize()
    frames = []
    t = start
    while t <= end:
        t2 = min(t + CHUNK, end)
        params = {
            "latitude": lats,
            "longitude": lons,
            "hourly": ",".join(v + SUFFIX for v in VARIABLES),
            "start_date": t.date().isoformat(),
            "end_date": t2.date().isoformat(),
            "timezone": "GMT",
        }
        frames.append(parse(get(URL, params).json(), names, pd.Timestamp.now(tz="UTC")))
        t = t2 + pd.Timedelta(days=1)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
