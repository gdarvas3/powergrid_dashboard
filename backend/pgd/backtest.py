"""Walk-forward backtest: refit monthly on an expanding window, forecast each day of the month
as if issued at 10:00 the day before, and score against MAVIR's forecast and naive baselines."""

from __future__ import annotations

import datetime as dt
import json
import logging

import numpy as np
import pandas as pd

from . import config, features, model

log = logging.getLogger(__name__)
OUT_DIR = config.DATA_DIR / "backtest"
METHODS = {
    "model": "LightGBM (ours)",
    "tso": "MAVIR day-ahead",
    "naive_7d": "Same time last week",
    "naive_2d": "Same time 2 days ago",
    "tso_adj": "MAVIR, bias-corrected",
}


def bias_corrected(tso: pd.Series, load: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """MAVIR forecast minus its mean error over the 30 days ending two days before delivery
    (a correction that was known at issue time). MAVIR's forecast runs ~170 MW below the
    'üzemirányítási' actual in most years, so this is the fair benchmark for shape."""
    err = (tso - load).dropna()
    daily = err.groupby(err.index.floor("D")).mean()
    bias = daily.rolling(30, min_periods=20).mean().shift(2)
    return pd.Series(tso.reindex(index).to_numpy() - bias.reindex(index.floor("D")).to_numpy(), index=index)


def metrics(actual: pd.Series, pred: pd.Series) -> dict:
    e = pred - actual
    return {
        "mae": float(e.abs().mean()),
        "mape": float((e.abs() / actual.abs()).mean() * 100),
        "rmse": float(np.sqrt((e**2).mean())),
        "bias": float(e.mean()),
        "n": int(len(e)),
    }


def score(df: pd.DataFrame) -> dict:
    """df: index ts_utc, columns actual + METHODS. Rows where any method is missing are dropped."""
    df = df.dropna(subset=["actual", *METHODS])
    local = df.index.tz_convert(config.LOCAL_TZ)
    # Hungary's UTC offset is a whole hour, so UTC hours are local hours; flooring in UTC
    # avoids the ambiguous 02:00 on the autumn clock change.
    hourly = df.groupby(df.index.floor("h")).mean() if len(df) else df

    def table(frame):
        return {m: metrics(frame["actual"], frame[m]) for m in METHODS}

    def by(keys):
        out = {}
        for k, part in df.groupby(keys):
            out[str(k)] = {m: metrics(part["actual"], part[m]) for m in METHODS}
        return out

    day_type = pd.Series([features.day_type(d) for d in local.date], index=df.index).map(
        {0: "working day", 1: "Saturday", 2: "Sunday / holiday"}
    )
    return {
        "methods": METHODS,
        "period": [str(local.min().date()), str(local.max().date())] if len(df) else None,
        "overall": table(df),
        "overall_hourly": table(hourly),
        "by_hour": by(local.hour),
        "by_day_type": by(day_type),
        "by_month": by(local.strftime("%Y-%m")),
    }


def run(start: str, end: str) -> dict:
    load, weather, tso = features.load_history(), features.weather_history(), features.tso_forecast()
    days = model.complete_days(load)
    first = min(days) + dt.timedelta(days=8)
    days = [d for d in days if d >= first]
    log.info("building features for %d days", len(days))
    X = features.build(days, load, weather)
    y = load.reindex(X.index)

    months = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="MS", inclusive="left")
    preds = []
    for m0 in months:
        m1 = m0 + pd.offsets.MonthBegin(1)
        d0, d1 = m0.date(), m1.date()
        # Train only on days whose actuals were known before the month's first issue time (D-1 10:00).
        train = (X["day"] < d0 - dt.timedelta(days=1)) & y.notna() & X["lag7"].notna()
        test = (X["day"] >= d0) & (X["day"] < d1)
        if not test.any():
            continue
        mdl = model.fit(X[train], y[train])
        preds.append(model.predict(mdl, X[test]))
        log.info("%s: trained on %d rows, predicted %d", m0.strftime("%Y-%m"), int(train.sum()), int(test.sum()))

    pred = pd.concat(preds)
    out = pd.DataFrame(
        {
            "actual": y.reindex(pred.index),
            "model": pred,
            "tso": tso.reindex(pred.index),
            "naive_7d": X.loc[pred.index, "lag7"],
            "naive_2d": X.loc[pred.index, "lag2"],
            "tso_adj": bias_corrected(tso, load, pred.index),
        }
    )
    res = score(out)
    res["coverage"] = {c: int(out[c].notna().sum()) for c in out}
    res["generated_at"] = pd.Timestamp.now(tz="UTC").isoformat()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out.reset_index().to_parquet(OUT_DIR / "predictions.parquet", index=False)
    (OUT_DIR / "metrics.json").write_text(json.dumps(res, indent=2))
    return res
