import { useMemo } from "react";
import { qs, useApi, type Range, type SeriesPayload } from "../api";
import { Card, Empty } from "../components/Card";
import { EChart } from "../components/EChart";
import { hbars, timeSeries, type LineSpec } from "../charts";
import { GEN_GROUPS, genGroup, type Theme } from "../theme";

export function Generation({ t, range, zone }: { t: Theme; range: Range; zone: string }) {
  const { data, error, loading } = useApi<SeriesPayload>(`/api/generation${qs({ zone, ...range })}`);

  const grouped = useMemo(() => {
    if (!data) return null;
    const n = data.timestamps.length;
    const sums: Record<string, (number | null)[]> = {};
    for (const s of data.series) {
      const g = genGroup(s.name);
      const acc = (sums[g] ??= new Array(n).fill(null));
      s.values.forEach((v, i) => {
        if (v !== null) acc[i] = (acc[i] ?? 0) + v;
      });
    }
    const groups = GEN_GROUPS.filter((g) => sums[g.key]?.some((v) => v !== null && Math.abs(v) > 0.5));
    return { groups, sums };
  }, [data]);

  if (error) return <Empty>Could not load generation: {error}</Empty>;
  if (!data || !grouped) return <Empty>Loading…</Empty>;
  if (!data.timestamps.length || !grouped.groups.length) return <Empty>No generation data for {zone} in this period.</Empty>;

  const lines: LineSpec[] = grouped.groups.map((g) => ({ name: g.key, values: grouped.sums[g.key], color: t.cat[g.slot], area: true, stack: "gen" }));
  const load = data.load?.find((s) => s.name === "actual");
  if (load) lines.push({ name: "Load", values: load.values, color: t.text });

  const totals = grouped.groups.map((g) => grouped.sums[g.key].reduce<number>((a, v) => a + Math.max(0, v ?? 0), 0));
  const all = totals.reduce((a, b) => a + b, 0);
  const shares = grouped.groups
    .map((g, i) => ({ name: g.key, value: all ? (100 * totals[i]) / all : 0, color: t.cat[g.slot] }))
    .sort((a, b) => b.value - a.value);

  return (
    <div className="grid">
      <Card
        wide
        dim={loading}
        title={`Generation mix, ${zone}`}
        subtitle={`MW, stacked by source (${data.resolution} average). The line is total load; the gap between stack and line is net import.`}
        table={{ timestamps: data.timestamps, series: lines.map((l) => ({ name: l.name, values: l.values })), resolution: data.resolution }}
      >
        <EChart label={`Generation mix for ${zone}`} height={420} option={timeSeries(t, data.timestamps, lines, { unit: "MW", resolution: data.resolution })} />
      </Card>
      <Card title="Share of generation in period" subtitle="Energy-weighted, % (net imports excluded)">
        <EChart label="Share of generation by source" height={Math.max(160, shares.length * 34)} option={hbars(t, shares, "%")} />
      </Card>
    </div>
  );
}
