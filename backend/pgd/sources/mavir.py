"""MAVIR system load and MAVIR's own load forecast (keyless xlsx export of chart 7678).

Checked on 2026-12-01 against the ENTSO-E series published via energy-charts:
- timestamps (after dropping the stray seconds) mark the START of the quarter-hour;
- "Nettó rendszerterhelés tény - üzemirányítási" equals ENTSO-E actual total load (MAE 7 MW);
- "Nettó rendszerterhelés becslés" equals ENTSO-E day-ahead total load forecast (MAE 8 MW).
MAVIR allows about 60 exports per hour per IP.
"""

from __future__ import annotations

import io
import warnings

import pandas as pd

from .http import get

URL = "https://www.mavir.hu/rtdwweb/webuser/chart/7678/export"
CHUNK = pd.Timedelta(days=180)

COLUMNS = {
    "Nettó rendszerterhelés tény - üzemirányítási": "actual",
    "Nettó rendszerterhelés becslés": "tso_forecast",
    "Bruttó tény rendszerterhelés": "actual_gross",
    "Bruttó rendszerterhelés becslés": "tso_forecast_gross",
}


def parse(content: bytes, fetched_at: pd.Timestamp) -> pd.DataFrame:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # "Workbook contains no default style"
        raw = pd.read_excel(io.BytesIO(content))
    ts = pd.to_datetime(raw["Időpont"], format="%Y.%m.%d %H:%M:%S %z", utc=True).dt.floor("15min")
    missing = [c for c in COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"MAVIR export is missing columns {missing}; got {list(raw.columns)}")
    frames = []
    for col, series in COLUMNS.items():
        frames.append(
            pd.DataFrame(
                {"ts_utc": ts, "zone": "HU", "series": series, "value": pd.to_numeric(raw[col], errors="coerce")}
            )
        )
    df = pd.concat(frames, ignore_index=True)
    df["unit"], df["source"], df["fetched_at"] = "MW", "mavir", fetched_at
    return df.drop_duplicates(["ts_utc", "series"], keep="last")


def fetch(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Load and MAVIR forecast for [start, end), any span (chunked)."""
    start = pd.Timestamp(start).tz_convert("UTC").floor("15min")
    end = pd.Timestamp(end).tz_convert("UTC")
    frames = []
    t = start
    while t < end:
        t2 = min(t + CHUNK, end)
        # The export starts one interval after fromTime, so ask from 15 minutes earlier.
        params = {
            "exportType": "xlsx",
            "fromTime": int((t - pd.Timedelta("15min")).timestamp() * 1000),
            "toTime": int(t2.timestamp() * 1000),
            "periodType": "min",
            "period": 15,
        }
        r = get(URL, params=params)
        frames.append(parse(r.content, pd.Timestamp.now(tz="UTC")))
        t = t2
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    return df[(df.ts_utc >= start) & (df.ts_utc < end)]
