import pandas as pd

from pgd.sources import energy_charts, entsoe, mavir, open_meteo


def test_mavir_parse(fixture_bytes, now):
    df = mavir.parse(fixture_bytes("mavir_7678.xlsx"), now)
    assert set(df.series) == set(mavir.COLUMNS.values())
    assert str(df.ts_utc.dt.tz) == "UTC"
    # Stray seconds are dropped and timestamps sit on quarter-hours.
    assert (df.ts_utc.dt.second == 0).all() and (df.ts_utc.dt.minute % 15 == 0).all()
    actual = df[df.series == "actual"].set_index("ts_utc")["value"]
    # First row "2026.11.28 00:15:53 +0100" -> 2026-11-27 23:15 UTC.
    assert actual.index.min() == pd.Timestamp("2026-11-27T23:15Z")
    assert 3000 < actual.median() < 9000
    assert not df.duplicated(["ts_utc", "series"]).any()


def test_mavir_actual_matches_energy_charts_load(fixture_bytes, fixture_json, now):
    """Guards the timestamp convention: MAVIR actual == ENTSO-E actual load at the same quarter-hour."""
    m = mavir.parse(fixture_bytes("mavir_7678.xlsx"), now)
    m = m[m.series == "actual"].set_index("ts_utc")["value"]
    ec = energy_charts.parse_public_power(fixture_json("ec_public_power_hu.json"), "HU", now)["load"].set_index("ts_utc")["value"]
    j = pd.concat([m, ec], axis=1, join="inner").dropna()
    assert len(j) > 80
    assert (j.iloc[:, 0] - j.iloc[:, 1]).abs().mean() < 25


def test_mavir_forecast_matches_entsoe_day_ahead(fixture_bytes, fixture_json, now):
    m = mavir.parse(fixture_bytes("mavir_7678.xlsx"), now)
    m = m[m.series == "tso_forecast"].set_index("ts_utc")["value"]
    ec = energy_charts.parse_load_forecast(fixture_json("ec_load_forecast_hu.json"), "HU", now).set_index("ts_utc")["value"]
    j = pd.concat([m, ec], axis=1, join="inner").dropna()
    assert (j.iloc[:, 0] - j.iloc[:, 1]).abs().mean() < 25


def test_energy_charts_price(fixture_json, now):
    df = energy_charts.parse_price(fixture_json("ec_price_hu.json"), "HU", now)
    assert len(df) == 96 and (df.series == "day_ahead").all() and (df.unit == "EUR/MWh").all()


def test_energy_charts_public_power_split(fixture_json, now):
    p = energy_charts.parse_public_power(fixture_json("ec_public_power_hu.json"), "HU", now)
    gen_types = set(p["generation"].series)
    assert "Nuclear" in gen_types and "Solar" in gen_types
    assert not gen_types & energy_charts.NON_GENERATION
    assert energy_charts.NET_TRADE not in gen_types
    assert set(p["load"].series) == {"actual"}
    assert set(p["net_import"].series) == {"NET"}


def test_energy_charts_cbpf_units_and_sign(fixture_json, now):
    df = energy_charts.parse_cbpf(fixture_json("ec_cbpf_hu.json"), "HU", now)
    assert set(df.series) == {"AT", "HR", "RO", "RS", "SK", "SI", "UA", "NET"}
    w = df.pivot(index="ts_utc", columns="series", values="value")
    # GW -> MW, and NET equals the sum of borders.
    assert w["NET"].abs().max() > 100
    assert ((w.drop(columns="NET").sum(axis=1) - w["NET"]).abs() < 5).all()
    # Consistent with "Cross border electricity trading" (positive = net import) from public_power.
    trade = energy_charts.parse_public_power(fixture_json("ec_public_power_hu.json"), "HU", now)["net_import"]
    assert abs(trade.value.iloc[0] - w["NET"].iloc[0]) < 100


def test_energy_charts_cbpf_drops_unpublished_quarter_hour(fixture_json, now):
    d = fixture_json("ec_cbpf_hu.json")
    for c in d["countries"]:  # last quarter-hour: only Romania published, others 0.0
        c["data"][-1] = 0.083 if c["name"] in ("Romania", "sum") else 0.0
    df = energy_charts.parse_cbpf(d, "HU", now)
    last = df[df.ts_utc == pd.Timestamp(d["unix_seconds"][-1], unit="s", tz="UTC")]
    assert len(last) == 8 and last.value.isna().all()
    assert df[df.ts_utc != last.ts_utc.iloc[0]].value.notna().all()


def test_energy_charts_price_keeps_unit(fixture_json, now):
    d = fixture_json("ec_price_hu.json")
    assert set(energy_charts.parse_price(d, "HU", now).unit) == {"EUR/MWh"}
    d["unit"] = "UAH / MWh"
    assert set(energy_charts.parse_price(d, "UA", now).unit) == {"UAH/MWh"}


def test_open_meteo_parse(fixture_json, now):
    df = open_meteo.parse(fixture_json("om_previous_runs.json"), ["budapest", "debrecen"], now)
    assert set(df.series) == {f"{p}:{v}" for p in ("budapest", "debrecen") for v in open_meteo.VARIABLES}
    assert len(df) == 2 * 3 * 48


def test_entsoe_prices_keep_currency():
    idx = pd.date_range("2026-11-30", periods=3, freq="1h", tz="Europe/Kiev")
    df = pd.DataFrame({"Price": [5340.0, 9000.0, 13600.0], "Currency": "UAH"}, index=idx)
    out = entsoe.prices_frame(df, "UA")
    assert set(out.unit) == {"UAH/MWh"} and len(out) == 3


def test_entsoe_net_position_mixed_resolution():
    q = pd.date_range("2026-11-30T00:00Z", periods=8, freq="15min")
    h = pd.date_range("2026-11-30T00:00Z", periods=2, freq="1h")
    net = entsoe.net_position({"AT": pd.Series(100.0, index=q), "RS": pd.Series([10.0, 20.0], index=h)})
    assert len(net) == 8
    assert net.iloc[0] == 110.0 and net.iloc[3] == 110.0 and net.iloc[4] == 120.0


def test_entsoe_net_position_needs_every_border():
    q = pd.date_range("2026-11-30T00:00Z", periods=4, freq="15min")
    net = entsoe.net_position({"AT": pd.Series(100.0, index=q), "SK": pd.Series([1.0, None, 3.0, 4.0], index=q)})
    assert list(net.index) == [q[0], q[2], q[3]]


def test_entsoe_generation_mapping():
    idx = pd.date_range("2026-11-01", periods=4, freq="15min", tz="Europe/Brussels")
    cols = pd.MultiIndex.from_tuples(
        [
            ("Fossil Gas", "Actual Aggregated"),
            ("Hydro Pumped Storage", "Actual Aggregated"),
            ("Hydro Pumped Storage", "Actual Consumption"),
            ("Hydro Run-of-river and pondage", "Actual Aggregated"),
            ("Solar", "Actual Aggregated"),
            ("Solar", "Actual Consumption"),
            ("Energy storage", "Actual Aggregated"),
            ("Energy storage", "Actual Consumption"),
        ]
    )
    df = pd.DataFrame([[100.0, 10.0, 5.0, 20.0, 30.0, 0.0, 4.0, 3.0]] * 4, index=idx, columns=cols)
    out = entsoe.normalise_generation(df, "AT")
    w = out.pivot(index="ts_utc", columns="series", values="value")
    assert set(w.columns) == {
        "Fossil gas",
        "Hydro pumped storage",
        "Hydro pumped storage consumption",
        "Hydro Run-of-River",
        "Solar",  # the all-zero Solar consumption column is dropped
        "Battery",
        "Battery Consumption",
    }
    assert (w["Hydro pumped storage consumption"] == -5.0).all()
    assert str(w.index.tz) == "UTC"
