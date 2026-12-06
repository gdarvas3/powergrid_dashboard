import { useEffect, useMemo, useState } from "react";
import { formatTs, qs, useApi, type Range, type SeriesPayload } from "../api";
import { Card, Empty } from "../components/Card";
import { EChart } from "../components/EChart";
import { FlowMap } from "../components/FlowMap";
import { timeSeries } from "../charts";
import { zoneColor, type Theme } from "../theme";

const NAMES: Record<string, string> = { AT: "Austria", SK: "Slovakia", UA: "Ukraine", RO: "Romania", RS: "Serbia", HR: "Croatia", SI: "Slovenia" };

export function Flows({ t, range }: { t: Theme; range: Range }) {
  const { data, error, loading } = useApi<SeriesPayload>(`/api/flows${qs({ ...range })}`);
  const [picked, setPicked] = useState<number | null>(null); // null = follow the latest complete quarter-hour

  const borders = useMemo(() => (data ? data.series.filter((s) => s.name !== "NET") : []), [data]);
  const net = data?.series.find((s) => s.name === "NET");
  // Latest timestamp where at least six of seven borders have a value.
  const latest = useMemo(() => {
    if (!data) return 0;
    for (let i = data.timestamps.length - 1; i >= 0; i--) {
      if (borders.filter((b) => b.values[i] !== null).length >= Math.min(6, borders.length)) return i;
    }
    return data.timestamps.length - 1;
  }, [data, borders]);
  useEffect(() => setPicked(null), [data]);

  if (error) return <Empty>Could not load flows: {error}</Empty>;
  if (!data) return <Empty>Loading…</Empty>;
  if (!data.timestamps.length) return <Empty>No flow data in this period.</Empty>;

  const index = picked ?? latest;
  const lines = borders.map((s) => ({ name: NAMES[s.name] ?? s.name, values: s.values, color: zoneColor(t, s.name) }));
  return (
    <div className="grid">
      <Card
        wide
        dim={loading}
        title="Flows across Hungary's borders"
        subtitle={`Physical flows at ${formatTs(data.timestamps[index], data.resolution)}. Arrows point the way power moves; width scales with MW. Hover an arrow for details.`}
        table={{
          timestamps: [],
          labels: borders.map((b) => NAMES[b.name] ?? b.name).concat("Net (all borders)"),
          series: [{ name: "MW into Hungary", values: borders.map((b) => b.values[index]).concat(net?.values[index] ?? null) }],
          resolution: data.resolution,
        }}
      >
        <FlowMap
          t={t}
          timestamps={data.timestamps}
          borders={borders.map((b) => ({ zone: b.name, values: b.values }))}
          net={net?.values ?? []}
          index={index}
        />
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 4 }}>
          <input
            type="range"
            min={0}
            max={data.timestamps.length - 1}
            value={index}
            onChange={(e) => setPicked(Number(e.target.value))}
            aria-label="Time"
            style={{ flex: 1, padding: 0, border: 0, minHeight: 24, background: "transparent" }}
          />
          <span className="mono" style={{ fontSize: 12, minWidth: 150, textAlign: "right" }}>
            {formatTs(data.timestamps[index], data.resolution)}
          </span>
          <button className="ghost" onClick={() => setPicked(null)} disabled={picked === null}>
            Latest
          </button>
        </div>
      </Card>
      <Card
        wide
        dim={loading}
        title="Hungary's net position"
        subtitle="MW. Above zero: Hungary imports; below zero: Hungary exports. Sum of physical flows on all borders."
        table={net ? { timestamps: data.timestamps, series: [{ name: "Net import", values: net.values }], resolution: data.resolution } : undefined}
      >
        {net ? (
          <EChart
            label="Hungary net import"
            height={260}
            option={timeSeries(t, data.timestamps, [{ name: "Net import", values: net.values, color: zoneColor(t, "HU"), area: true }], {
              unit: "MW",
              resolution: data.resolution,
              zeroLine: true,
            })}
          />
        ) : (
          <Empty>No net position data.</Empty>
        )}
      </Card>
      <Card
        wide
        dim={loading}
        title="Physical flows per border"
        subtitle="MW, positive = flow into Hungary. Click legend entries to hide borders."
        table={{ timestamps: data.timestamps, series: lines.map((l) => ({ name: l.name, values: l.values })), resolution: data.resolution }}
      >
        <EChart label="Physical flows per border" height={380} option={timeSeries(t, data.timestamps, lines, { unit: "MW", resolution: data.resolution, zeroLine: true })} />
      </Card>
    </div>
  );
}
