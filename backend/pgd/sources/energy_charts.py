"""energy-charts.info public API (Fraunhofer ISE), keyless.

Licence (checked 2026-12-01): CC BY 4.0 with attribution to Energy-Charts, except
day-ahead prices for zones other than HU, AT, SI, which are for private and internal use only.
"""

from __future__ import annotations

import pandas as pd

from .. import config
from .http import get

BASE = "https://api.energy-charts.info"
CHUNK = pd.Timedelta(days=90)
SOURCE = "energy-charts"

# Series in /public_power that are not generation types.
NON_GENERATION = {"Load", "Residual load", "Renewable share of load", "Renewable share of generation"}
NET_TRADE = "Cross border electricity trading"
CBPF_NAMES = {z.ec_cbpf_name: z.code for z in config.ZONES.values()}


def _chunks(start: pd.Timestamp, end: pd.Timestamp):
    t = pd.Timestamp(start).tz_convert("UTC")
    end = pd.Timestamp(end).tz_convert("UTC")
    while t < end:
        t2 = min(t + CHUNK, end)
        yield t, t2
        t = t2


def _params(t: pd.Timestamp, t2: pd.Timestamp) -> dict:
    # The API accepts ISO timestamps; use UTC with an explicit offset.
    return {"start": t.isoformat(), "end": (t2 - pd.Timedelta("1s")).isoformat()}


def _frame(ts, values, zone, series, unit, fetched_at) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts_utc": pd.to_datetime(ts, unit="s", utc=True),
            "zone": zone,
            "series": series,
            "value": pd.to_numeric(pd.Series(values, dtype="object"), errors="coerce"),
            "unit": unit,
            "source": SOURCE,
            "fetched_at": fetched_at,
        }
    )


def parse_price(d: dict, zone: str, fetched_at) -> pd.DataFrame:
    """Keeps the published unit: UA-IPS comes in UAH/MWh, which the API keeps out of EUR charts."""
    if not d.get("unix_seconds"):
        return pd.DataFrame()
    unit = str(d.get("unit") or "EUR/MWh").replace(" ", "")
    return _frame(d["unix_seconds"], d["price"], zone, "day_ahead", unit, fetched_at)


def parse_public_power(d: dict, zone: str, fetched_at) -> dict[str, pd.DataFrame]:
    """Returns {"generation": ..., "load": ..., "net_import": ...}."""
    ts = d.get("unix_seconds") or []
    gen, load, net = [], [], []
    for pt in d.get("production_types", []):
        name = pt["name"]
        if name == "Load":
            load.append(_frame(ts, pt["data"], zone, "actual", "MW", fetched_at))
        elif name == NET_TRADE:
            net.append(_frame(ts, pt["data"], zone, "NET", "MW", fetched_at))
        elif name not in NON_GENERATION:
            gen.append(_frame(ts, pt["data"], zone, name, "MW", fetched_at))
    cat = lambda xs: pd.concat(xs, ignore_index=True) if xs else pd.DataFrame()  # noqa: E731
    return {"generation": cat(gen), "load": cat(load), "net_import": cat(net)}


def parse_cbpf(d: dict, zone: str, fetched_at) -> pd.DataFrame:
    """Physical flows in GW from the API -> MW; positive = import into `zone`."""
    ts = d.get("unix_seconds") or []
    out = []
    for c in d.get("countries", []):
        code = CBPF_NAMES.get(c["name"])
        if c["name"] == "sum":
            code = "NET"
        if code is None:
            continue
        f = _frame(ts, c["data"], zone, code, "MW", fetched_at)
        f["value"] = f["value"] * 1000.0
        out.append(f)
    if not out:
        return pd.DataFrame()
    df = pd.concat(out, ignore_index=True)
    # The newest quarter-hour often has 0.0 for borders not yet published; treat a
    # timestamp with five or more exact zeros on individual borders as not yet available.
    # Values become NaN (not dropped) so an upsert also blanks zeros stored by an earlier fetch.
    borders = df[df.series != "NET"]
    zeros = borders[borders.value == 0.0].groupby("ts_utc").size()
    incomplete = zeros[zeros >= 5].index
    df.loc[df.ts_utc.isin(incomplete), "value"] = float("nan")
    return df


def parse_load_forecast(d: dict, zone: str, fetched_at) -> pd.DataFrame:
    if not d.get("unix_seconds"):
        return pd.DataFrame()
    return _frame(d["unix_seconds"], d["forecast_values"], zone, "tso_forecast", "MW", fetched_at)


def _now():
    return pd.Timestamp.now(tz="UTC")


def fetch_prices(zone: str, start, end) -> pd.DataFrame:
    bzn = config.ZONES[zone].ec_bzn
    frames = [parse_price(get(f"{BASE}/price", {"bzn": bzn, **_params(a, b)}).json(), zone, _now()) for a, b in _chunks(start, end)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def fetch_public_power(zone: str, start, end) -> dict[str, pd.DataFrame]:
    country = config.ZONES[zone].ec_country
    parts: dict[str, list] = {"generation": [], "load": [], "net_import": []}
    for a, b in _chunks(start, end):
        p = parse_public_power(get(f"{BASE}/public_power", {"country": country, **_params(a, b)}).json(), zone, _now())
        for k, v in p.items():
            parts[k].append(v)
    return {k: pd.concat(v, ignore_index=True) if v else pd.DataFrame() for k, v in parts.items()}


def fetch_flows(zone: str, start, end) -> pd.DataFrame:
    country = config.ZONES[zone].ec_country
    frames = [parse_cbpf(get(f"{BASE}/cbpf", {"country": country, **_params(a, b)}).json(), zone, _now()) for a, b in _chunks(start, end)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def fetch_load_forecast(zone: str, start, end) -> pd.DataFrame:
    country = config.ZONES[zone].ec_country
    frames = []
    for a, b in _chunks(start, end):
        d = get(
            f"{BASE}/public_power_forecast",
            {"country": country, "production_type": "load", "forecast_type": "day-ahead", **_params(a, b)},
        ).json()
        frames.append(parse_load_forecast(d, zone, _now()))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
