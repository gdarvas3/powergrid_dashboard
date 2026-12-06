import pandas as pd
from fastapi.testclient import TestClient

from pgd import store


def _rows(dataset_series, zone, start, n, freq, value, unit="MW"):
    return pd.DataFrame(
        {
            "ts_utc": pd.date_range(start, periods=n, freq=freq),
            "zone": zone,
            "series": dataset_series,
            "value": value,
            "unit": unit,
            "source": "test",
            "fetched_at": pd.Timestamp("2026-12-01T00:00Z"),
        }
    )


def _client(monkeypatch):
    monkeypatch.setenv("PGD_AUTO_REFRESH", "0")
    from pgd.api.main import app

    return TestClient(app)


def test_timestamps_are_epoch_milliseconds(tmp_store, monkeypatch):
    store.upsert("load", _rows("actual", "HU", "2026-11-29T23:00Z", 96, "15min", 5000.0))
    r = _client(monkeypatch).get("/api/load", params={"start": "2026-11-30", "end": "2026-11-30", "res": "15min"})
    assert r.status_code == 200
    d = r.json()
    assert d["timestamps"][0] == int(pd.Timestamp("2026-11-29T23:00Z").timestamp() * 1000)
    assert len(d["timestamps"]) == 96
    assert d["series"][0]["values"][0] == 5000.0


def test_hourly_series_spread_over_quarter_hours(tmp_store, monkeypatch):
    store.upsert("prices", _rows("day_ahead", "RS", "2026-11-29T23:00Z", 24, "1h", 100.0, "EUR/MWh"))
    store.upsert("prices", _rows("day_ahead", "UA", "2026-11-29T23:00Z", 24, "1h", 9000.0, "UAH/MWh"))
    r = _client(monkeypatch).get("/api/prices", params={"zones": "RS,UA", "start": "2026-11-30", "end": "2026-11-30", "res": "15min"})
    d = r.json()
    rs = next(s for s in d["series"] if s["name"] == "RS")
    assert sum(v is not None for v in rs["values"]) == 96
    assert "UA" not in {s["name"] for s in d["series"]}
    assert d["other_currency"] == {"UA": "UAH/MWh"}


def test_static_export_matches_the_api_and_hides_error_text(tmp_store, tmp_path, monkeypatch):
    import json

    from pgd import config, static_export

    today = pd.Timestamp.now(tz=config.LOCAL_TZ).normalize()
    store.upsert("load", _rows("actual", "HU", today.tz_convert("UTC") - pd.Timedelta(days=2), 96, "15min", 5000.0))
    (tmp_store / "ingest_status.json").write_text(json.dumps({"prices:RO": {"error": "ConnectionError: /api?securityToken=secret"}}))
    out = tmp_path / "site"
    n, _ = static_export.run(out)
    assert n == len(list(out.glob("*.json")))

    rng = {"start": (today - pd.Timedelta(days=7)).date().isoformat(), "end": (today + pd.Timedelta(days=1)).date().isoformat()}
    api = _client(monkeypatch).get("/api/load", params=rng).json()
    assert json.loads((out / "load.7d.json").read_text()) == api
    assert sum(v is not None for v in api["series"][0]["values"]) == 96
    # one file per request the frontend makes: see the useApi() calls in frontend/src
    for name in ["overview", "status", "flows.0d", "flows.30d.h", "prices.90d", "prices.365d.h", "prices.7d.UA.h", "generation.7d.SK", "generation.0d.HU.h"]:
        assert (out / f"{name}.json").exists(), name
    assert "secret" not in (out / "status.json").read_text()
