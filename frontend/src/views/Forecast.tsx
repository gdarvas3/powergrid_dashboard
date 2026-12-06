import { num, qs, useApi, type Metrics, type Range, type SeriesPayload } from "../api";
import { Card, Empty } from "../components/Card";
import { EChart } from "../components/EChart";
import { categoryLines, timeSeries } from "../charts";
import { METHOD_SLOT, type Theme } from "../theme";

const ORDER = ["model", "tso", "tso_adj", "naive_7d", "naive_2d"];

function MetricsTable({ m, which }: { m: Metrics; which: "overall" | "overall_hourly" }) {
  const rows = ORDER.filter((k) => m[which][k]);
  const best = Math.min(...rows.map((k) => m[which][k].mape));
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Method</th>
            <th>MAE (MW)</th>
            <th>MAPE (%)</th>
            <th>RMSE (MW)</th>
            <th>Bias (MW)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((k) => {
            const r = m[which][k];
            return (
              <tr key={k} className={r.mape === best ? "best" : ""}>
                <td>
                  {m.methods[k]}
                  {r.mape === best && <span className="badge">lowest error</span>}
                </td>
                <td>{num(r.mae)}</td>
                <td>{num(r.mape, 2)}</td>
                <td>{num(r.rmse)}</td>
                <td>{num(r.bias)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function GroupTable({ m, group, label }: { m: Metrics; group: "by_day_type" | "by_month"; label: string }) {
  const keys = Object.keys(m[group]).sort();
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{label}</th>
            {ORDER.map((k) => (
              <th key={k}>{m.methods[k]}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {keys.map((g) => {
            const best = Math.min(...ORDER.map((k) => m[group][g][k]?.mape ?? Infinity));
            return (
              <tr key={g}>
                <td>{g}</td>
                {ORDER.map((k) => (
                  <td key={k} className={m[group][g][k]?.mape === best ? "best" : ""}>
                    {num(m[group][g][k]?.mape, 2)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Forecast({ t, range }: { t: Theme; range: Range }) {
  const load = useApi<SeriesPayload>(`/api/load${qs({ ...range })}`);
  const metrics = useApi<Metrics>("/api/forecast/metrics");

  let chart = null;
  if (load.error) chart = <Empty>Could not load data: {load.error}</Empty>;
  else if (!load.data) chart = <Empty>Loading…</Empty>;
  else {
    const d = load.data;
    const get = (n: string) => d.series.find((s) => s.name === n)?.values;
    const live = get("model");
    const bt = get("model_backtest");
    const model = d.timestamps.map((_, i) => live?.[i] ?? bt?.[i] ?? null);
    const lines = [
      { name: "Actual", values: get("actual") ?? [], color: t.text, width: 2 },
      { name: "MAVIR day-ahead", values: get("tso_forecast") ?? [], color: t.cat[METHOD_SLOT.tso], width: 1.5 },
      { name: "LightGBM (ours)", values: model, color: t.cat[METHOD_SLOT.model], width: 1.5 },
    ].filter((l) => l.values.some((v) => v !== null));
    chart = (
      <Card
        wide
        dim={load.loading}
        title="Hungarian load: actual vs day-ahead forecasts"
        subtitle="Net system load, MW. Both forecasts are issued the day before delivery: MAVIR's in the morning, ours at 10:00 (backtest up to the end of the last full month, live forecasts after that)."
        table={{ timestamps: d.timestamps, series: lines.map((l) => ({ name: l.name, values: l.values })), resolution: d.resolution }}
      >
        <EChart label="Actual load and forecasts" height={400} option={timeSeries(t, d.timestamps, lines, { unit: "MW", resolution: d.resolution, directLabels: true })} />
      </Card>
    );
  }

  const m = metrics.data;
  const byHour = m
    ? (() => {
        const hours = Array.from({ length: 24 }, (_, h) => String(h));
        const labels = hours.map((h) => `${h.padStart(2, "0")}:00`);
        const lines = ORDER.map((k) => ({
          name: m.methods[k],
          values: hours.map((h) => m.by_hour[h]?.[k]?.mae ?? null),
          color: t.cat[METHOD_SLOT[k]],
        }));
        return { labels, lines };
      })()
    : null;

  return (
    <div className="grid">
      {chart}
      {metrics.error ? (
        <Card wide title="Backtest">
          <Empty>No backtest yet. Run <code>uv run pgd backtest</code>.</Empty>
        </Card>
      ) : !m ? (
        <Card wide title="Backtest">
          <Empty>Loading…</Empty>
        </Card>
      ) : (
        <>
          <Card
            title="Backtest accuracy, 15-minute"
            subtitle={`${m.period[0]} to ${m.period[1]}, walk-forward with monthly refits. Scored on ${num(m.overall.model.n)} quarter-hours where all methods have a value.`}
          >
            <MetricsTable m={m} which="overall" />
          </Card>
          <Card title="Backtest accuracy, hourly averages" subtitle="Same forecasts averaged to hours first, as hourly products are usually compared.">
            <MetricsTable m={m} which="overall_hourly" />
          </Card>
          {byHour && (
            <Card
              wide
              title="Mean absolute error by hour of day"
              subtitle="MW, Budapest time"
              table={{ labels: byHour.labels, timestamps: [], series: byHour.lines.map((l) => ({ name: l.name, values: l.values })), resolution: "h" }}
            >
              <EChart label="Forecast error by hour of day" height={320} option={categoryLines(t, byHour.labels, byHour.lines, "MW")} />
            </Card>
          )}
          <Card title="MAPE by day type" subtitle="%, lowest per row highlighted">
            <GroupTable m={m} group="by_day_type" label="Day type" />
          </Card>
          <Card title="MAPE by month" subtitle="%, lowest per row highlighted">
            <GroupTable m={m} group="by_month" label="Month" />
          </Card>
        </>
      )}
    </div>
  );
}
