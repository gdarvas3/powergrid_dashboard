"""FastAPI app: JSON time series for the dashboard, plus the built frontend."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
from contextlib import asynccontextmanager
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

from .. import backtest, config, ingest, store

log = logging.getLogger("pgd.api")
REFRESH_EVERY = 3600
Res = Literal["auto", "15min", "h", "D"]

# Stable stacking order for generation (baseload at the bottom, variable renewables on top).
GEN_ORDER = [
    "Nuclear",
    "Fossil brown coal / lignite",
    "Fossil hard coal",
    "Fossil coal-derived gas",
    "Fossil gas",
    "Fossil oil",
    "Waste",
    "Others",
    "Biomass",
    "Geothermal",
    "Other renewables",
    "Hydro Run-of-River",
    "Hydro water reservoir",
    "Hydro pumped storage",
    "Energy storage",
    "Wind offshore",
    "Wind onshore",
    "Solar",
]


# ---------------------------------------------------------------- background refresh


def _refresh_due() -> bool:
    last = ingest.read_status().get("load:HU", {}).get("last_attempt")
    return last is None or pd.Timestamp.now(tz="UTC") - pd.Timestamp(last) > pd.Timedelta(minutes=55)


def _issue_forecast_if_due() -> None:
    from .. import model

    now_local = pd.Timestamp.now(tz=config.LOCAL_TZ)
    if now_local.hour < 10:
        return
    tomorrow = (now_local + pd.Timedelta(days=1)).normalize()
    have = store.read("model_forecasts", zones=["HU"], start=tomorrow.tz_convert("UTC"), end=(tomorrow + pd.Timedelta(days=1)).tz_convert("UTC"))
    if have.empty:
        model.forecast_tomorrow()


async def _refresh_loop() -> None:
    await asyncio.sleep(5)
    while True:
        try:
            if _refresh_due():
                await asyncio.to_thread(ingest.run)
            await asyncio.to_thread(_issue_forecast_if_due)
        except Exception:  # noqa: BLE001
            log.exception("background refresh failed")
        await asyncio.sleep(REFRESH_EVERY)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_refresh_loop()) if config.auto_refresh() else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Power grid dashboard", lifespan=lifespan)


# ---------------------------------------------------------------- helpers


def _range(start: str | None, end: str | None, default_back: int = 7, default_fwd: int = 2) -> tuple[pd.Timestamp, pd.Timestamp]:
    today = pd.Timestamp.now(tz=config.LOCAL_TZ).normalize()
    s = pd.Timestamp(start).tz_localize(config.LOCAL_TZ) if start else today - pd.Timedelta(days=default_back)
    e = pd.Timestamp(end).tz_localize(config.LOCAL_TZ) + pd.Timedelta(days=1) if end else today + pd.Timedelta(days=default_fwd)
    if e <= s:
        raise HTTPException(400, "end must be after start")
    if e - s > pd.Timedelta(days=800):
        raise HTTPException(400, "range too long (max 800 days)")
    return s.tz_convert("UTC"), e.tz_convert("UTC")


def _resolution(res: str, start: pd.Timestamp, end: pd.Timestamp) -> str:
    if res != "auto":
        return res
    span = end - start
    if span <= pd.Timedelta(days=10):
        return "15min"
    if span <= pd.Timedelta(days=95):
        return "h"
    return "D"


def _resample(w: pd.DataFrame, rule: str, start, end) -> pd.DataFrame:
    """Resample each column to `rule` in local time. Hourly-native columns are spread over
    their four quarter-hours when the target is 15 min."""
    if w.empty:
        return w
    w = w.tz_convert(config.LOCAL_TZ) if w.index.tz is not None else w
    if rule == "15min":
        grid = pd.date_range(start.tz_convert(config.LOCAL_TZ), end.tz_convert(config.LOCAL_TZ), freq="15min", inclusive="left")
        out = {}
        for c in w.columns:
            s = w[c].dropna()
            step = s.index.to_series().diff().median() if len(s) >= 2 else pd.Timedelta("15min")
            s = s.reindex(grid.union(s.index)).reindex(grid)
            out[c] = s.ffill(limit=3) if step >= pd.Timedelta("1h") else s
        return pd.DataFrame(out, index=grid)
    return w.resample(rule).mean()


def _payload(w: pd.DataFrame, rule: str, order: list[str] | None = None, unit: str = "MW") -> dict:
    cols = [c for c in (order or []) if c in w.columns] + sorted(c for c in w.columns if c not in (order or []))
    # as_unit: pandas 3 indexes may be in us or ns; the frontend wants epoch milliseconds.
    ts = w.index.tz_convert("UTC").as_unit("ms").asi8.tolist() if len(w) else []
    return {
        "resolution": rule,
        "unit": unit,
        "timestamps": ts,
        "series": [
            {"name": c, "values": [None if not np.isfinite(v) else round(float(v), 2) for v in w[c].to_numpy(dtype="float64")]}
            for c in cols
        ],
    }


def _wide(dataset: str, zones: list[str], start, end, series: list[str] | None = None, column: str = "series", eur_only: bool = False) -> pd.DataFrame:
    df = store.read(dataset, zones=zones, series=series, start=start, end=end)
    if eur_only and not df.empty:
        df = df[df.unit == "EUR/MWh"]
    return store.wide(df, column=column)


# ---------------------------------------------------------------- routes


@app.get("/api/zones")
def zones():
    return [
        {"code": z.code, "name": z.name, "lat": z.lat, "lon": z.lon, "neighbour": z.code != "HU"} for z in config.ZONES.values()
    ]


@app.get("/api/generation")
def generation(zone: str = "HU", start: str | None = None, end: str | None = None, res: Res = "auto"):
    if zone not in config.ZONES:
        raise HTTPException(404, f"unknown zone {zone}")
    s, e = _range(start, end, default_fwd=1)
    rule = _resolution(res, s, e)
    w = _wide("generation", [zone], s, e)
    w = w.loc[:, (w.abs().max() > 0.5)] if not w.empty else w  # drop all-zero types
    load = _wide("load", [zone], s, e, series=["actual"])
    out = _payload(_resample(w, rule, s, e), rule, GEN_ORDER)
    out["load"] = _payload(_resample(load, rule, s, e), rule)["series"]
    out["zone"] = zone
    return out


@app.get("/api/flows")
def flows(start: str | None = None, end: str | None = None, res: Res = "auto"):
    s, e = _range(start, end, default_fwd=1)
    rule = _resolution(res, s, e)
    w = _wide("flows", ["HU"], s, e)
    return {**_payload(_resample(w, rule, s, e), rule, [*config.NEIGHBOURS, "NET"]), "zone": "HU", "sign": "positive = import into HU"}


@app.get("/api/prices")
def prices(zones: str = Query(",".join(config.ZONES)), start: str | None = None, end: str | None = None, res: Res = "auto"):
    zs = [z for z in zones.split(",") if z in config.ZONES]
    s, e = _range(start, end)
    rule = _resolution(res, s, e)
    w = _wide("prices", zs, s, e, column="zone", eur_only=True)
    out = _payload(_resample(w, rule, s, e), rule, list(config.ZONES), unit="EUR/MWh")
    present = {x["name"] for x in out["series"]}
    out["missing"] = [z for z in zs if z not in present]
    out["other_currency"] = _other_currency_zones(zs, s, e)
    return out


def _other_currency_zones(zones: list[str], s, e) -> dict[str, str]:
    df = store.read("prices", zones=zones, start=s, end=e)
    other = df[df.unit != "EUR/MWh"].drop_duplicates("zone")
    return dict(zip(other.zone, other.unit))


@app.get("/api/load")
def load(start: str | None = None, end: str | None = None, res: Res = "auto"):
    s, e = _range(start, end)
    rule = _resolution(res, s, e)
    w = _wide("load", ["HU"], s, e, series=["actual", "tso_forecast"])
    mf = _wide("model_forecasts", ["HU"], s, e)
    if not mf.empty:
        w = w.join(mf.rename(columns={"lgbm": "model"}), how="outer")
    bt_path = backtest.OUT_DIR / "predictions.parquet"
    if bt_path.exists():
        bt = pd.read_parquet(bt_path)
        bt["ts_utc"] = pd.to_datetime(bt["ts_utc"], utc=True)
        bt = bt[(bt.ts_utc >= s) & (bt.ts_utc < e)].set_index("ts_utc")[["model"]].rename(columns={"model": "model_backtest"})
        if not bt.empty:
            w = w.join(bt, how="outer")
    return _payload(_resample(w, rule, s, e), rule, ["actual", "tso_forecast", "model", "model_backtest"])


@app.get("/api/forecast/metrics")
def forecast_metrics():
    path = backtest.OUT_DIR / "metrics.json"
    if not path.exists():
        raise HTTPException(404, "no backtest yet: run `pgd backtest`")
    return json.loads(path.read_text())


@app.get("/api/overview")
def overview():
    now = pd.Timestamp.now(tz="UTC")
    s = now - pd.Timedelta(days=2)
    e = now + pd.Timedelta(days=2)

    def latest(w: pd.DataFrame, col: str, before=now):
        if w.empty or col not in w:
            return None
        x = w[col].dropna()
        x = x[x.index <= before]
        return None if x.empty else {"ts": int(x.index[-1].value // 1_000_000), "value": round(float(x.iloc[-1]), 1)}

    load_w = _wide("load", ["HU"], s, e, series=["actual", "tso_forecast"])
    flows_w = _wide("flows", ["HU"], now - pd.Timedelta(days=7), e)
    prices_w = _wide("prices", list(config.ZONES), s, e, column="zone", eur_only=True)
    gen = store.read("generation", zones=["HU"], start=now - pd.Timedelta(hours=6), end=now)
    ren_share = None
    if not gen.empty:
        last_ts = gen.ts_utc.max()
        g = gen[gen.ts_utc == last_ts]
        pos = g[g.value > 0]
        total = pos.value.sum()
        if total > 0:
            ren = pos[pos.series.isin(config.RENEWABLE_TYPES)].value.sum()
            ren_share = {"ts": int(last_ts.value // 1_000_000), "value": round(100 * ren / total, 1)}

    today = now.tz_convert(config.LOCAL_TZ).normalize()
    price_rows = []
    for z in config.ZONES.values():
        p = prices_w[z.code].dropna() if z.code in prices_w else pd.Series(dtype=float)
        p_local = p.tz_convert(config.LOCAL_TZ) if not p.empty else p
        day_avg = lambda d: (round(float(p_local[p_local.index.normalize() == d].mean()), 2) if not p.empty and (p_local.index.normalize() == d).any() else None)  # noqa: E731
        price_rows.append(
            {"zone": z.code, "name": z.name, "now": latest(prices_w, z.code), "today_avg": day_avg(today), "tomorrow_avg": day_avg(today + pd.Timedelta(days=1))}
        )
    load_now = latest(load_w, "actual")
    load_fc = None
    if load_now and "tso_forecast" in load_w:
        v = load_w["tso_forecast"].get(pd.Timestamp(load_now["ts"], unit="ms", tz="UTC"))
        load_fc = None if v is None or pd.isna(v) else {"ts": load_now["ts"], "value": round(float(v), 1)}

    price_max = None
    if "HU" in prices_w:
        p = prices_w["HU"].dropna()
        p = p[p.index.tz_convert(config.LOCAL_TZ).normalize() == today]
        if not p.empty:
            price_max = {"ts": int(p.idxmax().value // 1_000_000), "value": round(float(p.max()), 2)}

    net_7d = None
    if "NET" in flows_w:
        n = flows_w["NET"].dropna()
        n = n[n.index <= now]
        if not n.empty:
            net_7d = round(float(n.mean()), 1)

    backtest_mape = None
    mpath = backtest.OUT_DIR / "metrics.json"
    if mpath.exists():
        backtest_mape = round(json.loads(mpath.read_text())["overall"]["model"]["mape"], 2)

    return {
        "generated_at": int(now.value // 1_000_000),
        "hu": {
            "load": load_now,
            "load_forecast": load_fc,
            "price": latest(prices_w, "HU"),
            "price_max_today": price_max,
            "net_import": latest(flows_w, "NET"),
            "net_import_7d_avg": net_7d,
            "renewable_share": ren_share,
            "backtest_mape": backtest_mape,
        },
        "borders": [{"zone": nb, "name": config.ZONES[nb].name, **(latest(flows_w, nb) or {"ts": None, "value": None})} for nb in config.NEIGHBOURS],
        "prices": price_rows,
    }


@app.get("/api/status")
def status():
    return {
        "entsoe_enabled": bool(config.entsoe_token()),
        "market_source": "entsoe" if config.entsoe_token() else "energy-charts",
        "auto_refresh": config.auto_refresh(),
        "jobs": ingest.read_status(),
        "datasets": store.summary(),
        "today": dt.date.today().isoformat(),
    }


if config.FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
