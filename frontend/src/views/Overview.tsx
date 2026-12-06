import { useMemo, useState } from "react";
import { formatTs, num, qs, useApi, type Overview as OverviewData, type Range, type SeriesPayload } from "../api";
import { Empty } from "../components/Card";
import { GEN_GROUPS, genGroup, zoneColor, type Theme } from "../theme";

const ZONES: [string, string][] = [
  ["HU", "Hungary"],
  ["AT", "Austria"],
  ["SK", "Slovakia"],
  ["RO", "Romania"],
  ["RS", "Serbia"],
  ["HR", "Croatia"],
  ["SI", "Slovenia"],
  ["UA", "Ukraine"],
];

const hhmm = (ms: number | null | undefined) =>
  ms ? new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Budapest", hour: "2-digit", minute: "2-digit" }).format(ms) : "–";
const signed = (v: number | null | undefined, digits = 0) => (v === null || v === undefined ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + num(Math.abs(v), digits));
const mean = (xs: (number | null)[]) => {
  const v = xs.filter((x): x is number => x !== null);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
};

/** SVG path for a sparkline; null values break the line. */
function sparkPath(values: (number | null)[], lo: number, hi: number, W = 1000, H = 100): string {
  const n = values.length;
  let d = "";
  let pen = false;
  values.forEach((v, i) => {
    if (v === null) {
      pen = false;
      return;
    }
    const x = (i / Math.max(1, n - 1)) * W;
    const y = H - ((v - lo) / (hi - lo || 1)) * H;
    d += `${pen ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)} `;
    pen = true;
  });
  return d;
}

function Kpi({ label, value, unit, note }: { label: string; value: string; unit: string; note: string }) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <span className="kpi-value">
        {value}
        <span className="kpi-unit">{unit}</span>
      </span>
      <span className="kpi-note">{note}</span>
    </div>
  );
}

interface ZoneRow {
  code: string;
  name: string;
  now: number | null;
  day: number | null;
  vsHu: number | null;
  windowAvg: number | null;
  prices: (number | null)[];
  flowNow: number | null;
  flowAvg: number | null;
  unit?: string;
}

function toCsv(rows: ZoneRow[]): string {
  const head = ["zone", "price_now_eur_mwh", "day_avg_eur_mwh", "vs_hu_eur_mwh", "window_avg_eur_mwh", "flow_to_hu_now_mw", "flow_to_hu_window_avg_mw"];
  const f = (v: number | null) => (v === null ? "" : v.toFixed(2));
  return [head.join(","), ...rows.map((r) => [r.code, f(r.now), f(r.day), f(r.vsHu), f(r.windowAvg), f(r.flowNow), f(r.flowAvg)].join(","))].join("\n");
}

export function Overview({ t, range }: { t: Theme; range: Range }) {
  const ov = useApi<OverviewData>("/api/overview");
  const prices = useApi<SeriesPayload>(`/api/prices${qs({ ...range, res: "h" })}`);
  const flows = useApi<SeriesPayload>(`/api/flows${qs({ ...range, res: "h" })}`);
  const gen = useApi<SeriesPayload>(`/api/generation${qs({ zone: "HU", ...range, res: "h" })}`);
  const [asTable, setAsTable] = useState(false);

  const mix = useMemo(() => {
    if (!gen.data) return null;
    const totals: Record<string, number> = {};
    for (const s of gen.data.series) {
      const g = genGroup(s.name);
      totals[g] = (totals[g] ?? 0) + s.values.reduce<number>((a, v) => a + Math.max(0, v ?? 0), 0);
    }
    const all = Object.values(totals).reduce((a, b) => a + b, 0);
    if (!all) return [];
    return GEN_GROUPS.map((g) => ({ name: g.key, color: t.cat[g.slot], share: (100 * (totals[g.key] ?? 0)) / all }))
      .filter((g) => g.share > 0.05)
      .sort((a, b) => b.share - a.share);
  }, [gen.data, t]);

  const rows: ZoneRow[] | null = useMemo(() => {
    if (!ov.data) return null;
    const p = ov.data.prices;
    const huDay = p.find((x) => x.zone === "HU")?.today_avg ?? null;
    const series = (payload: SeriesPayload | null, name: string) => payload?.series.find((s) => s.name === name)?.values ?? [];
    // The window ends tomorrow; cut the sparklines where the newest published price ends.
    let last = -1;
    for (const s of prices.data?.series ?? []) s.values.forEach((v, i) => v !== null && i > last && (last = i));
    return ZONES.map(([code, name]) => {
      const pr = p.find((x) => x.zone === code);
      const border = ov.data!.borders.find((b) => b.zone === code);
      const priceVals = series(prices.data, code).slice(0, last + 1);
      const flowVals = series(flows.data, code === "HU" ? "NET" : code);
      return {
        code,
        name,
        now: pr?.now?.value ?? null,
        day: pr?.today_avg ?? null,
        vsHu: code !== "HU" && pr?.today_avg != null && huDay !== null ? pr.today_avg - huDay : null,
        windowAvg: mean(priceVals),
        prices: priceVals,
        flowNow: code === "HU" ? (ov.data!.hu.net_import?.value ?? null) : (border?.value ?? null),
        flowAvg: mean(flowVals),
        unit: prices.data?.other_currency?.[code],
      };
    });
  }, [ov.data, prices.data, flows.data]);

  if (ov.error) return <Empty>Could not load overview: {ov.error}</Empty>;
  if (!ov.data || !rows) return <Empty>Loading…</Empty>;
  const hu = ov.data.hu;

  // One y-scale for every sparkline, so the cards compare at a glance.
  const allPrices = rows.flatMap((r) => r.prices).filter((v): v is number => v !== null);
  const lo = allPrices.length ? Math.min(...allPrices) : 0;
  const hi = allPrices.length ? Math.max(...allPrices) : 1;
  const flowsTs = hu.net_import?.ts ?? null;

  const download = () => {
    const blob = new Blob([toCsv(rows)], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `zones_${range.start}_${range.end}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <section className="kpis" aria-label="Hungary now">
        <Kpi
          label="Load"
          value={num(hu.load?.value)}
          unit="MW"
          note={`${hhmm(hu.load?.ts)}${hu.load_forecast ? ` · MAVIR fcst ${num(hu.load_forecast.value)}` : ""}`}
        />
        <Kpi label="Price" value={num(hu.price?.value, 2)} unit="€/MWh" note={`day avg ${num(rows[0].day, 2)}`} />
        <Kpi
          label={(hu.net_import?.value ?? 0) < 0 ? "Net export" : "Net import"}
          value={signed(hu.net_import?.value)}
          unit="MW"
          note={`${hhmm(hu.net_import?.ts)} · 7d avg ${signed(hu.net_import_7d_avg)}`}
        />
        <Kpi label="Renewables" value={num(hu.renewable_share?.value, 1)} unit="%" note={`of generation, ${hhmm(hu.renewable_share?.ts)}`} />
        <Kpi label="Day max price" value={num(hu.price_max_today?.value, 2)} unit="€/MWh" note={`at ${hhmm(hu.price_max_today?.ts)}`} />
        <Kpi label="Load forecast error" value={num(hu.backtest_mape, 2)} unit="% MAPE" note="ours, 12-month backtest" />
      </section>

      <section className="card" aria-label="Generation mix" style={{ opacity: gen.loading ? 0.55 : 1 }}>
        <div className="card-head" style={{ marginBottom: 6 }}>
          <h2 style={{ fontSize: 13, fontWeight: 600 }}>Hungarian generation mix, {range.start} to {range.end}</h2>
          <span className="sub" style={{ margin: 0 }}>
            share of energy · imports excluded
          </span>
        </div>
        {mix && mix.length ? (
          <>
            <div className="mixbar" role="img" aria-label={mix.map((m) => `${m.name} ${m.share.toFixed(1)}%`).join(", ")}>
              {mix.map((m) => (
                <span key={m.name} title={`${m.name} ${m.share.toFixed(1)}%`} style={{ flex: `${m.share} 0 0`, background: m.color }} />
              ))}
            </div>
            <div className="legend" style={{ marginTop: 8 }}>
              {mix.map((m) => (
                <span key={m.name}>
                  <span className="swatch" style={{ background: m.color }} />
                  {m.name} <span className="mono">{m.share.toFixed(1)}%</span>
                </span>
              ))}
            </div>
          </>
        ) : (
          <Empty>{gen.error ?? "No generation data in this window."}</Empty>
        )}
      </section>

      <div className="card-head" style={{ margin: "4px 0 0", alignItems: "center" }}>
        <h2>Zones</h2>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="ghost" onClick={() => setAsTable((s) => !s)} aria-pressed={asTable}>
            {asTable ? "Cards" : "Table"}
          </button>
          <button className="ghost" onClick={download}>
            Export CSV
          </button>
        </div>
      </div>

      {asTable ? (
        <section className="card">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Zone</th>
                  <th>Price now</th>
                  <th>Day avg</th>
                  <th>vs HU</th>
                  <th>Window avg</th>
                  <th>Flow to HU now</th>
                  <th>Flow window avg</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.code} className={r.unit ? "muted" : ""}>
                    <td>
                      <span className="swatch" style={{ background: zoneColor(t, r.code), marginRight: 8 }} />
                      {r.name}
                    </td>
                    <td>{r.unit ? r.unit : num(r.now, 2)}</td>
                    <td>{num(r.day, 2)}</td>
                    <td>{signed(r.vsHu, 2)}</td>
                    <td>{num(r.windowAvg, 1)}</td>
                    <td>{signed(r.flowNow)}</td>
                    <td>{signed(r.flowAvg)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        <section className="zones" aria-label="Zones" style={{ opacity: prices.loading || flows.loading ? 0.55 : 1 }}>
          {rows.map((r) => (
            <article key={r.code} className="zone" style={{ boxShadow: `inset 0 3px 0 ${zoneColor(t, r.code)}` }}>
              <div className="zone-head">
                <h2>{r.name}</h2>
                <span className="mono fine">{r.code}</span>
              </div>
              <div className="trio">
                <span>Price now</span>
                <span>Day avg</span>
                <span>vs HU</span>
                <b>{r.unit ? "–" : num(r.now, 2)}</b>
                <b>{num(r.day, 2)}</b>
                <b>{r.code === "HU" ? "–" : signed(r.vsHu, 2)}</b>
              </div>
              {r.unit ? (
                <>
                  <div className="spark-empty">Price published in {r.unit.split("/")[0]}, not compared</div>
                  <span className="fine">&nbsp;</span>
                </>
              ) : r.prices.some((v) => v !== null) ? (
                <>
                  <svg className="spark" viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label={`${r.name} day-ahead price over the window`}>
                    <path d={sparkPath(r.prices, lo, hi)} fill="none" stroke={zoneColor(t, r.code)} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
                  </svg>
                  <span className="fine">
                    Hourly price, shared scale {num(lo)}–{num(hi)} · avg <span className="mono">{num(r.windowAvg, 1)}</span> €/MWh
                  </span>
                </>
              ) : (
                <>
                  <div className="spark-empty">No prices in this window</div>
                  <span className="fine">&nbsp;</span>
                </>
              )}
              <div className="duo">
                <span>{r.code === "HU" ? "Net import now" : "Flow to HU now"}</span>
                <span>Window avg</span>
                <b>{signed(r.flowNow)} MW</b>
                <b>{signed(r.flowAvg)} MW</b>
              </div>
            </article>
          ))}
        </section>
      )}

      <p className="fine" style={{ margin: 0 }}>
        Flows: physical, positive = into Hungary{flowsTs ? `, latest at ${formatTs(flowsTs)}` : ""}. Prices: SDAC day-ahead.
      </p>
    </div>
  );
}
