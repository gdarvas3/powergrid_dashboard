import { useMemo } from "react";
import { localDate, localHour, qs, useApi, type Range, type SeriesPayload } from "../api";
import { Card, Empty } from "../components/Card";
import { EChart } from "../components/EChart";
import { heatmap, timeSeries } from "../charts";
import { zoneColor, type Theme } from "../theme";

const NAMES: Record<string, string> = { HU: "Hungary", AT: "Austria", SK: "Slovakia", UA: "Ukraine", RO: "Romania", RS: "Serbia", HR: "Croatia", SI: "Slovenia" };

export function Prices({ t, range, zone }: { t: Theme; range: Range; zone: string }) {
  const { data, error, loading } = useApi<SeriesPayload>(`/api/prices${qs({ ...range })}`);
  const hourly = useApi<SeriesPayload>(`/api/prices${qs({ ...range, zones: zone, res: "h" })}`);

  const heat = useMemo(() => {
    const d = hourly.data;
    const s = d?.series.find((x) => x.name === zone);
    if (!d || !s) return null;
    const days: string[] = [];
    const idx = new Map<string, number>();
    const cells: [number, number, number | null][] = [];
    d.timestamps.forEach((ts, i) => {
      const day = localDate(ts);
      if (!idx.has(day)) {
        idx.set(day, days.length);
        days.push(day);
      }
      if (s.values[i] !== null) cells.push([idx.get(day)!, localHour(ts), s.values[i]]);
    });
    return { days, cells };
  }, [hourly.data, zone]);

  if (error) return <Empty>Could not load prices: {error}</Empty>;
  if (!data) return <Empty>Loading…</Empty>;
  if (!data.timestamps.length) return <Empty>No price data in this period.</Empty>;

  const lines = data.series.map((s) => ({ name: NAMES[s.name] ?? s.name, values: s.values, color: zoneColor(t, s.name) }));
  const hu = data.series.find((s) => s.name === "HU");
  const spreads = hu
    ? data.series
        .filter((s) => s.name !== "HU")
        .map((s) => ({
          name: `${NAMES[s.name]} − Hungary`,
          values: s.values.map((v, i) => (v === null || hu.values[i] === null ? null : v - (hu.values[i] as number))),
          color: zoneColor(t, s.name),
          width: 1.5,
        }))
    : [];
  const other = Object.entries(data.other_currency ?? {});
  const noData = (data.missing ?? []).filter((z) => !(z in (data.other_currency ?? {})));
  const missing =
    (other.length ? ` Left out, not in EUR: ${other.map(([z, u]) => `${NAMES[z] ?? z} (${u})`).join(", ")}.` : "") +
    (noData.length ? ` No prices published for: ${noData.map((z) => NAMES[z] ?? z).join(", ")}.` : "");

  return (
    <div className="grid">
      <Card
        wide
        dim={loading}
        title="Day-ahead prices"
        subtitle={`EUR/MWh, ${data.resolution} resolution. 15-minute products since 1 Oct 2025, hourly before.${missing}`}
        table={{ timestamps: data.timestamps, series: lines.map((l) => ({ name: l.name, values: l.values })), resolution: data.resolution, digits: 2 }}
      >
        <EChart label="Day-ahead prices by zone" height={380} option={timeSeries(t, data.timestamps, lines, { unit: "EUR/MWh", resolution: data.resolution, digits: 2, zeroLine: true })} />
      </Card>
      <Card
        wide
        dim={loading}
        title="Spread against Hungary"
        subtitle="EUR/MWh. Above zero: the neighbour is more expensive than Hungary. Near-zero spread between market-coupled neighbours means the border was not congested."
        table={{ timestamps: data.timestamps, series: spreads.map((l) => ({ name: l.name, values: l.values })), resolution: data.resolution, digits: 2 }}
      >
        <EChart label="Price spread against Hungary" height={320} option={timeSeries(t, data.timestamps, spreads, { unit: "EUR/MWh", resolution: data.resolution, digits: 2, zeroLine: true })} />
      </Card>
      <Card wide dim={hourly.loading} title={`Hourly price pattern, ${NAMES[zone] ?? zone}`} subtitle="EUR/MWh, hourly average. Columns are days, rows are hours (Budapest time).">
        {heat && heat.cells.length ? (
          <EChart label={`Hour by day price heatmap for ${zone}`} height={420} option={heatmap(t, heat.days, heat.cells, "EUR/MWh")} />
        ) : (
          <Empty>No prices for {NAMES[zone] ?? zone} in this period.</Empty>
        )}
      </Card>
    </div>
  );
}
