"""ENTSO-E Transparency Platform via entsoe-py. Active only when ENTSOE_API_TOKEN is set.

Returns the same long format and series names as the energy-charts source, so the rest of
the pipeline does not care which one supplied the data.
"""

from __future__ import annotations

import pandas as pd

from .. import config

SOURCE = "entsoe"

# entsoe-py production type names -> energy-charts names used throughout the app.
GENERATION_NAMES = {
    "Biomass": "Biomass",
    "Energy storage": "Battery",
    "Hydro Run-of-river and pondage": "Hydro Run-of-River",  # entsoe-py 1.0 spelling
    "Fossil Brown coal/Lignite": "Fossil brown coal / lignite",
    "Fossil Coal-derived gas": "Fossil coal-derived gas",
    "Fossil Gas": "Fossil gas",
    "Fossil Hard coal": "Fossil hard coal",
    "Fossil Oil": "Fossil oil",
    "Fossil Oil shale": "Fossil oil shale",
    "Fossil Peat": "Fossil peat",
    "Geothermal": "Geothermal",
    "Hydro Pumped Storage": "Hydro pumped storage",
    "Hydro Run-of-river and poundage": "Hydro Run-of-River",
    "Hydro Water Reservoir": "Hydro water reservoir",
    "Marine": "Marine",
    "Nuclear": "Nuclear",
    "Other": "Others",
    "Other renewable": "Other renewables",
    "Solar": "Solar",
    "Waste": "Waste",
    "Wind Offshore": "Wind offshore",
    "Wind Onshore": "Wind onshore",
}


_client = None


# energy-charts' spelling, so both sources write the same series.
CONSUMPTION_NAMES = {"Battery": "Battery Consumption"}


def client():
    """One shared client. entsoe-py defaults to no timeout, and a stalled TLS connection
    once held the ingest lock for 30+ minutes, so always set one."""
    global _client
    from entsoe import EntsoePandasClient

    token = config.entsoe_token()
    if not token:
        raise RuntimeError("ENTSOE_API_TOKEN is not set")
    if _client is None:
        _client = EntsoePandasClient(api_key=token, timeout=90, retry_count=2, retry_delay=10)
    return _client


def _no_data(fn):
    """Turn entsoe-py's 'no matching data' into our NoData, so ingest records it as such."""
    from functools import wraps

    from entsoe.exceptions import NoMatchingDataError

    from .http import NoData

    @wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except NoMatchingDataError as e:
            raise NoData(f"ENTSO-E has no data: {fn.__name__}{a[:1]}") from e

    return wrapper


def _ts(start, end):
    return pd.Timestamp(start).tz_convert("UTC"), pd.Timestamp(end).tz_convert("UTC")


def _long(s: pd.Series, zone: str, series: str, unit: str) -> pd.DataFrame:
    s = s.dropna()
    return pd.DataFrame(
        {
            "ts_utc": pd.DatetimeIndex(s.index).tz_convert("UTC"),
            "zone": zone,
            "series": series,
            "value": s.to_numpy(dtype="float64"),
            "unit": unit,
            "source": SOURCE,
            "fetched_at": pd.Timestamp.now(tz="UTC"),
        }
    )


def normalise_generation(df: pd.DataFrame, zone: str) -> pd.DataFrame:
    """entsoe-py generation frame (flat or MultiIndex columns) -> long rows.

    Consumption columns (e.g. pumped-storage pumping) become '<name> consumption' with
    negative values, matching how energy-charts reports them. Consumption columns that are
    empty or all zero (Austria publishes one for every type) are dropped.
    """
    frames = []
    for col in df.columns:
        if isinstance(col, tuple):
            psr, kind = col[0], col[1]
        else:
            psr, kind = col, "Actual Aggregated"
        name = GENERATION_NAMES.get(psr, psr)
        values = df[col].astype("float64")
        if kind == "Actual Consumption":
            if not (values.abs() >= 1).any():
                continue
            name, values = CONSUMPTION_NAMES.get(name, f"{name} consumption"), -values
        frames.append(_long(values, zone, name, "MW"))
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not out.empty:
        out = out.groupby(["ts_utc", "zone", "series", "unit", "source"], as_index=False).agg(
            value=("value", "sum"), fetched_at=("fetched_at", "max")
        )
    return out


# Areas whose day-ahead price is published under a different code than their other data.
PRICE_AREA = {"UA": "UA_IPS"}


@_no_data
def fetch_prices(zone: str, start, end) -> pd.DataFrame:
    """Day-ahead prices with the published currency as unit (UA_IPS publishes UAH)."""
    a, b = _ts(start, end)
    area = PRICE_AREA.get(zone, config.ZONES[zone].entsoe)
    df = client().query_day_ahead_prices(area, start=a, end=b, include_currency=True)
    return prices_frame(df, zone)


def prices_frame(df: pd.DataFrame, zone: str) -> pd.DataFrame:
    price_col = next(c for c in df.columns if str(c).lower().startswith("price"))
    cur_col = next((c for c in df.columns if str(c).lower().startswith("currency")), None)
    out = []
    currencies = df[cur_col].fillna("EUR") if cur_col is not None else pd.Series("EUR", index=df.index)
    for cur, part in df.groupby(currencies):
        out.append(_long(part[price_col].astype("float64"), zone, "day_ahead", f"{cur}/MWh"))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


@_no_data
def fetch_public_power(zone: str, start, end) -> dict[str, pd.DataFrame]:
    from entsoe.exceptions import NoMatchingDataError

    c, (a, b) = client(), _ts(start, end)
    area = config.ZONES[zone].entsoe
    gen = normalise_generation(c.query_generation(area, start=a, end=b), zone)
    try:
        load = _long(c.query_load(area, start=a, end=b).iloc[:, 0], zone, "actual", "MW")
    except NoMatchingDataError:
        load = pd.DataFrame()
    return {"generation": gen, "load": load, "net_import": pd.DataFrame()}


@_no_data
def fetch_flows(zone: str, start, end) -> pd.DataFrame:
    """Physical flows for `zone` with each neighbour; positive = import into `zone`.

    A border with no published data is skipped (and left out of NET) rather than failing all."""
    from entsoe.exceptions import NoMatchingDataError

    c, (a, b) = client(), _ts(start, end)
    area = config.ZONES[zone].entsoe
    borders: dict[str, pd.Series] = {}
    for nb in config.NEIGHBOURS if zone == "HU" else []:
        other = config.ZONES[nb].entsoe
        try:
            imp = c.query_crossborder_flows(other, area, start=a, end=b)
            exp = c.query_crossborder_flows(area, other, start=a, end=b)
        except NoMatchingDataError:
            continue
        borders[nb] = imp.sub(exp, fill_value=0)
    if not borders:
        raise NoMatchingDataError
    frames = [_long(s, zone, nb, "MW") for nb, s in borders.items()]
    frames.append(_long(net_position(borders), zone, "NET", "MW"))
    return pd.concat(frames, ignore_index=True)


def net_position(borders: dict[str, pd.Series]) -> pd.Series:
    """Sum of border flows on a 15-minute grid. Hourly borders are spread over their four
    quarter-hours; a quarter-hour is only summed when every border has a value."""
    cols = {}
    for nb, s in borders.items():
        s = s.copy()
        s.index = pd.DatetimeIndex(s.index).tz_convert("UTC")
        step = s.index.to_series().diff().median() if len(s) >= 2 else pd.Timedelta("15min")
        if step >= pd.Timedelta("1h"):
            grid = pd.date_range(s.index.min(), s.index.max() + pd.Timedelta("45min"), freq="15min")
            s = s.reindex(grid).ffill(limit=3)
        cols[nb] = s
    wide = pd.DataFrame(cols)
    return wide.sum(axis=1, min_count=len(cols)).dropna()


@_no_data
def fetch_load_forecast(zone: str, start, end) -> pd.DataFrame:
    a, b = _ts(start, end)
    df = client().query_load_forecast(config.ZONES[zone].entsoe, start=a, end=b)
    return _long(df.iloc[:, 0], zone, "tso_forecast", "MW")
