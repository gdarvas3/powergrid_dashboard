"""Backfill and incremental refresh.

Source priority:
- Hungarian load and MAVIR's forecast: MAVIR.
- Prices, generation, flows and neighbour load: ENTSO-E when a token is set, else energy-charts.
- Weather: Open-Meteo previous runs.
Each job is isolated: one failing source is logged in ingest_status.json and does not stop the rest.
"""

from __future__ import annotations

import json
import logging
import traceback

import pandas as pd

from . import config, store
from .sources import energy_charts, mavir, open_meteo
from .sources.http import NoData

log = logging.getLogger(__name__)
STATUS_FILE = "ingest_status.json"


def market_source():
    if config.entsoe_token():
        from .sources import entsoe

        return entsoe
    return energy_charts


def _utc(x) -> pd.Timestamp:
    ts = pd.Timestamp(x)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC").floor("15min")


def _record(job: str, ok: bool, rows: int = 0, error: str | None = None) -> None:
    path = config.DATA_DIR / STATUS_FILE
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        status = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        status = {}
    entry = status.get(job, {})
    entry["last_attempt"] = pd.Timestamp.now(tz="UTC").isoformat()
    if ok:
        entry.update(last_success=entry["last_attempt"], rows=rows, error=None)
    else:
        entry["error"] = error
    status[job] = entry
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, indent=2))
    tmp.replace(path)


def read_status() -> dict:
    try:
        return json.loads((config.DATA_DIR / STATUS_FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _redact(msg: str) -> str:
    """ENTSO-E request URLs carry the token, and connection errors quote the URL."""
    token = config.entsoe_token()
    return msg.replace(token, "***") if token else msg


def _run(job: str, fn) -> int:
    try:
        rows = fn()
        _record(job, True, rows)
        log.info("%-28s %8d rows", job, rows)
        return rows
    except NoData as e:
        _record(job, True, 0)
        log.info("%-28s no data published (%s)", job, e)
        return 0
    except Exception as e:  # noqa: BLE001 - keep other jobs running
        msg = _redact(str(e))
        _record(job, False, error=f"{type(e).__name__}: {msg}")
        log.error("%-28s FAILED: %s", job, msg)
        log.debug(_redact(traceback.format_exc()))
        return 0


def ingest_load(start, end) -> int:
    df = mavir.fetch(start, end)
    n = store.upsert("load", df)
    # Keep the first value we ever saw for future quarter-hours: what MAVIR published ahead of delivery.
    fc = df[(df.series == "tso_forecast") & (df.ts_utc > df.fetched_at)]
    store.upsert("tso_snapshots", fc, keep="first")
    return n


def ingest_weather(start, end) -> int:
    return store.upsert("weather", open_meteo.fetch(start, end))


def ingest_prices(zone, start, end) -> int:
    return store.upsert("prices", market_source().fetch_prices(zone, start, end))


def ingest_power(zone, start, end) -> int:
    parts = market_source().fetch_public_power(zone, start, end)
    n = store.upsert("generation", parts["generation"])
    if zone != "HU":  # HU load comes from MAVIR
        n += store.upsert("load", parts["load"])
    if not parts["net_import"].empty and zone != "HU":
        n += store.upsert("flows", parts["net_import"])
    return n


def ingest_flows(start, end) -> int:
    # drop_null=False: NaN marks quarter-hours withdrawn as incomplete, overwriting stale zeros.
    return store.upsert("flows", market_source().fetch_flows("HU", start, end), drop_null=False)


def run(
    load_start=None,
    market_start=None,
    end=None,
    zones: list[str] | None = None,
    datasets: set[str] | None = None,
) -> dict[str, int]:
    """Fetch everything in the given windows. Defaults are the incremental refresh window."""
    now = _now()
    end = _utc(end) if end is not None else now + pd.Timedelta(days=2)
    load_start = _utc(load_start) if load_start is not None else now - pd.Timedelta(days=3)
    market_start = _utc(market_start) if market_start is not None else now - pd.Timedelta(days=3)
    zones = zones or list(config.ZONES)
    want = lambda d: datasets is None or d in datasets  # noqa: E731
    results: dict[str, int] = {}
    with store.ingest_lock():
        if want("load"):
            results["load:HU"] = _run("load:HU", lambda: ingest_load(load_start, end))
        if want("weather"):
            results["weather:HU"] = _run("weather:HU", lambda: ingest_weather(load_start, end + pd.Timedelta(days=1)))
        if want("flows"):
            results["flows:HU"] = _run("flows:HU", lambda: ingest_flows(market_start, end))
        for z in zones:
            if want("prices"):
                results[f"prices:{z}"] = _run(f"prices:{z}", lambda z=z: ingest_prices(z, market_start, end))
            if want("generation"):
                results[f"generation:{z}"] = _run(f"generation:{z}", lambda z=z: ingest_power(z, market_start, min(end, now)))
    return results


def backfill(since: str | None = None, datasets: set[str] | None = None) -> dict[str, int]:
    now = _now()
    load_start = pd.Timestamp(since or config.LOAD_HISTORY_START, tz=config.LOCAL_TZ).tz_convert("UTC")
    market_start = (
        pd.Timestamp(since, tz=config.LOCAL_TZ).tz_convert("UTC")
        if since
        else (now - pd.Timedelta(days=config.MARKET_HISTORY_DAYS)).normalize()
    )
    return run(load_start=load_start, market_start=market_start, datasets=datasets)
