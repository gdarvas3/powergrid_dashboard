"""Features for the day-ahead Hungarian load forecaster.

The forecast for local delivery day D is issued at 10:00 Europe/Budapest on D-1. Every load
feature is computed from `history[history.index < cutoff]` with cutoff = issue time - 1 hour,
so nothing observed after the issue time can leak in (tested in tests/test_features.py).
Weather comes from Open-Meteo forecasts issued ~2 days before each hour (see sources/open_meteo.py).
"""

from __future__ import annotations

import datetime as dt
import re
from functools import lru_cache

import holidays
import numpy as np
import pandas as pd

from . import config, store

ISSUE_HOUR = 10
DATA_LAG = pd.Timedelta(hours=1)  # assume actuals are published with up to 1 h delay

FEATURES = [
    "qh",
    "hour",
    "dow",
    "month",
    "doy_sin",
    "doy_cos",
    "day_type",
    "is_bridge",
    "is_xmas",
    "lag2",
    "lag7",
    "lag2_daymean",
    "lag7_daymean",
    "lag2_day_type",
    "lag7_day_type",
    "last",
    "mean24",
    "temp",
    "rad",
    "cloud",
    "temp_daymean",
    "hdd",
    "cdd",
    "temp_daymean_lag2",
]


# ---------------------------------------------------------------- calendar

_SUBST = re.compile(r"(\d{4})\. (\d{2})\. (\d{2})\.")


@lru_cache(maxsize=None)
def _calendar(year: int) -> tuple[frozenset, frozenset, frozenset]:
    """(public holidays, bridge days off, working Saturdays) for a year."""
    hu = holidays.HU(years=[year - 1, year, year + 1])
    public, bridge, working = set(), set(), set()
    for d, name in hu.items():
        if "Pihenőnap" in name:
            bridge.add(d)
            m = _SUBST.search(name)
            if m:
                working.add(dt.date(int(m[1]), int(m[2]), int(m[3])))
        else:
            public.add(d)
    return frozenset(public), frozenset(bridge), frozenset(working)


def day_type(d: dt.date) -> int:
    """0 = working day, 1 = Saturday, 2 = Sunday / public holiday / bridge day off."""
    public, bridge, working = _calendar(d.year)
    if d in public or d in bridge or d.weekday() == 6:
        return 2
    if d in working:
        return 0
    return 1 if d.weekday() == 5 else 0


def is_bridge(d: dt.date) -> int:
    return int(d in _calendar(d.year)[1])


def is_xmas(d: dt.date) -> int:
    return int((d.month == 12 and d.day >= 24) or (d.month == 1 and d.day <= 2))


# ---------------------------------------------------------------- time helpers


def target_index(day: dt.date) -> pd.DatetimeIndex:
    """UTC start times of every quarter-hour of local day `day` (92/96/100 values)."""
    start = pd.Timestamp(day).tz_localize(config.LOCAL_TZ)
    end = pd.Timestamp(day + dt.timedelta(days=1)).tz_localize(config.LOCAL_TZ)
    return pd.date_range(start.tz_convert("UTC"), end.tz_convert("UTC"), freq="15min", inclusive="left", name="ts_utc")


def issue_time(day: dt.date) -> pd.Timestamp:
    return (pd.Timestamp(day - dt.timedelta(days=1)) + pd.Timedelta(hours=ISSUE_HOUR)).tz_localize(config.LOCAL_TZ).tz_convert("UTC")


# ---------------------------------------------------------------- inputs from the store


def load_history() -> pd.Series:
    """Hungarian actual net load (MW), 15-min, UTC index."""
    w = store.wide(store.read("load", zones=["HU"], series=["actual"]))
    return w["actual"].astype("float64") if "actual" in w else pd.Series(dtype="float64")


def tso_forecast() -> pd.Series:
    w = store.wide(store.read("load", zones=["HU"], series=["tso_forecast"]))
    return w["tso_forecast"].astype("float64") if "tso_forecast" in w else pd.Series(dtype="float64")


def weather_history() -> pd.DataFrame:
    """Population-weighted temp / radiation / cloud cover on a 15-min UTC grid."""
    df = store.read("weather", zones=["HU"])
    if df.empty:
        return pd.DataFrame(columns=["temp", "rad", "cloud"], dtype="float64")
    df[["point", "var"]] = df["series"].str.split(":", n=1, expand=True)
    df["w"] = df["point"].map({k: v[2] for k, v in config.WEATHER_POINTS.items()})
    df = df.dropna(subset=["value", "w"])
    df["wv"] = df["value"] * df["w"]
    g = df.groupby(["ts_utc", "var"])
    agg = (g["wv"].sum() / g["w"].sum()).unstack("var")
    agg = agg.rename(columns={"temperature_2m": "temp", "shortwave_radiation": "rad", "cloud_cover": "cloud"})
    agg.index = pd.DatetimeIndex(agg.index).tz_convert("UTC")
    grid = pd.date_range(agg.index.min(), agg.index.max() + pd.Timedelta("45min"), freq="15min")
    # Radiation is an hourly mean for the preceding hour; interpolating is a fair approximation at 15 min.
    return agg.reindex(agg.index.union(grid)).interpolate(method="time", limit=4).reindex(grid)


# ---------------------------------------------------------------- feature builder


def build(days, load: pd.Series, weather: pd.DataFrame, issue_override: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per quarter-hour of each delivery day. Index: ts_utc. Column `day` = local date."""
    load = load.dropna().sort_index()
    frames = []
    daily_temp = (
        weather["temp"].tz_convert(config.LOCAL_TZ).resample("D").mean() if not weather.empty else pd.Series(dtype="float64")
    )
    daily_temp.index = daily_temp.index.date
    for day in days:
        idx = target_index(day)
        issue = issue_override if issue_override is not None else issue_time(day)
        cutoff = issue - DATA_LAG
        hist = load[load.index < cutoff]
        if hist.empty:
            continue
        local = idx.tz_convert(config.LOCAL_TZ)
        lag2 = hist.reindex(idx - pd.Timedelta(hours=48)).to_numpy()
        lag7 = hist.reindex(idx - pd.Timedelta(hours=168)).to_numpy()
        d2, d7 = day - dt.timedelta(days=2), day - dt.timedelta(days=7)
        recent = hist[hist.index >= cutoff - pd.Timedelta(hours=24)]
        f = pd.DataFrame(
            {
                "day": day,
                "qh": local.hour * 4 + local.minute // 15,
                "hour": local.hour,
                "dow": day.weekday(),
                "month": day.month,
                "doy_sin": np.sin(2 * np.pi * day.timetuple().tm_yday / 365.25),
                "doy_cos": np.cos(2 * np.pi * day.timetuple().tm_yday / 365.25),
                "day_type": day_type(day),
                "is_bridge": is_bridge(day),
                "is_xmas": is_xmas(day),
                "lag2": lag2,
                "lag7": lag7,
                "lag2_daymean": np.nanmean(lag2) if np.isfinite(lag2).any() else np.nan,
                "lag7_daymean": np.nanmean(lag7) if np.isfinite(lag7).any() else np.nan,
                "lag2_day_type": day_type(d2),
                "lag7_day_type": day_type(d7),
                # Only trust "last" if it is recent; otherwise leave it missing.
                "last": hist.iloc[-1] if hist.index[-1] >= cutoff - pd.Timedelta(hours=3) else np.nan,
                "mean24": recent.mean() if len(recent) >= 48 else np.nan,
            },
            index=idx,
        )
        if not weather.empty:
            w = weather.reindex(idx)
            f["temp"], f["rad"], f["cloud"] = w["temp"].to_numpy(), w["rad"].to_numpy(), w["cloud"].to_numpy()
            tmean = daily_temp.get(day, np.nan)
            f["temp_daymean"] = tmean
            f["temp_daymean_lag2"] = daily_temp.get(d2, np.nan)
            f["hdd"] = max(0.0, 16.0 - tmean) if np.isfinite(tmean) else np.nan
            f["cdd"] = max(0.0, tmean - 22.0) if np.isfinite(tmean) else np.nan
        frames.append(f)
    if not frames:
        return pd.DataFrame(columns=["day", *FEATURES])
    out = pd.concat(frames)
    for c in FEATURES:
        if c not in out:
            out[c] = np.nan
    out[FEATURES] = out[FEATURES].astype("float64")
    return out
