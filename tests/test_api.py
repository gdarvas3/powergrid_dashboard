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
