import { useEffect, useMemo, useState } from "react";
import * as echarts from "echarts";
import type { Feature, FeatureCollection, Geometry, Position } from "geojson";
import type { Topology } from "topojson-specification";
import { feature } from "topojson-client";
import { formatTs, num } from "../api";
import { zoneColor, type Theme } from "../theme";
import { EChart } from "./EChart";

/** Country names as Natural Earth spells them, for the zones we show. */
const COUNTRY: Record<string, string> = {
  HU: "Hungary",
  AT: "Austria",
  SK: "Slovakia",
  UA: "Ukraine",
  RO: "Romania",
  RS: "Serbia",
  HR: "Croatia",
  SI: "Slovenia",
};

/** Where each arrow crosses the Hungarian border (lon, lat), and a point well inside each country
 * that sets the arrow's direction. Hand-placed on the border midpoints. */
const CROSSING: Record<string, [number, number]> = {
  AT: [16.55, 47.55],
  SK: [19.05, 48.08],
  UA: [22.55, 48.22],
  RO: [21.7, 47.0],
  RS: [19.95, 46.17],
  HR: [17.55, 45.93],
  SI: [16.35, 46.68],
};
const INSIDE: Record<string, [number, number]> = {
  HU: [19.4, 47.15],
  AT: [15.6, 47.75],
  SK: [19.2, 48.75],
  UA: [23.4, 48.5],
  RO: [23.1, 46.7],
  RS: [20.3, 45.2],
  HR: [16.7, 45.5],
  SI: [15.4, 46.3],
};
const NAME_AT: Record<string, [number, number]> = {
  AT: [14.4, 47.3],
  SK: [19.9, 49.05],
  UA: [24.1, 49.3],
  RO: [23.6, 46.1],
  RS: [20.6, 44.85],
  HR: [15.5, 45.05],
  SI: [14.9, 46.05],
};
const VIEW: [[number, number], [number, number]] = [
  [13.6, 49.6],
  [24.6, 44.6],
];

// Natural Earth 1:50m via world-atlas (public domain data, ISC package). Loaded on first use.
let mapReady: Promise<void> | null = null;
function ensureMap(): Promise<void> {
  mapReady ??= import("world-atlas/countries-50m.json").then((mod) => {
    const topo = ((mod as { default?: unknown }).default ?? mod) as Topology;
    const fc = feature(topo, topo.objects.countries) as unknown as FeatureCollection<Geometry, { name: string }>;
    const near = (f: Feature<Geometry, { name: string }>) => {
      let x0 = Infinity,
        x1 = -Infinity,
        y0 = Infinity,
        y1 = -Infinity;
      const walk = (c: unknown): void => {
        if (Array.isArray(c) && typeof c[0] === "number") {
          const [x, y] = c as Position;
          x0 = Math.min(x0, x);
          x1 = Math.max(x1, x);
          y0 = Math.min(y0, y);
          y1 = Math.max(y1, y);
        } else if (Array.isArray(c)) c.forEach(walk);
      };
      if (f.geometry && "coordinates" in f.geometry) walk(f.geometry.coordinates);
      // Keep countries overlapping the region; skip continent-sized ones (Russia) that wrap the globe.
      return x1 - x0 < 60 && x1 > 9 && x0 < 30 && y1 > 41 && y0 < 53;
    };
    echarts.registerMap("cee", {
      type: "FeatureCollection",
      features: fc.features.filter(near).map((f) => ({ ...f, properties: { name: f.properties.name } })),
    } as never);
  });
  return mapReady;
}

export interface BorderSeries {
  zone: string;
  values: (number | null)[];
}

/** Point `dist` degrees from the crossing along the neighbour→Hungary direction (negative = neighbour
 * side). Longitude is scaled by cos(lat) so directions look right on the map. */
function along(code: string, dist: number): [number, number] {
  const [bx, by] = CROSSING[code];
  const [nx, ny] = INSIDE[code];
  const [hx, hy] = INSIDE.HU;
  const k = Math.cos((47 * Math.PI) / 180);
  const dx = (hx - nx) * k,
    dy = hy - ny;
  const d = Math.hypot(dx, dy);
  return [bx + ((dx / d) * dist) / k, by + (dy / d) * dist];
}

/** Arrow across the border, pointing into Hungary when importing. */
function arrow(code: string, importing: boolean, half: number): [[number, number], [number, number]] {
  const a = along(code, -half);
  const b = along(code, half);
  return importing ? [a, b] : [b, a];
}

export function FlowMap({ t, timestamps, borders, net, index, height = 520 }: { t: Theme; timestamps: number[]; borders: BorderSeries[]; net: (number | null)[]; index: number; height?: number }) {
  const [ready, setReady] = useState(false);
  const reduced = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  useEffect(() => {
    ensureMap().then(() => setReady(true));
  }, []);

  // One width scale for the whole window, so scrubbing through time doesn't rescale arrows.
  const maxAbs = useMemo(() => Math.max(100, ...borders.flatMap((b) => b.values.map((v) => Math.abs(v ?? 0)))), [borders]);

  const option = useMemo<echarts.EChartsOption | null>(() => {
    if (!ready) return null;
    const ts = timestamps[index];
    const dark = t.mode === "dark";
    const land = dark ? "#1d2127" : "#e4e7ec";
    const zoneLand = dark ? "#262c35" : "#d6dbe2";
    const huLand = dark ? "#2e3a4b" : "#c4d3e8";
    const series: echarts.SeriesOption[] = [];
    const labels: { name: string; value: [number, number]; label: { position: string } }[] = [];

    for (const b of borders) {
      const v = b.values[index];
      if (v === null || v === undefined || !CROSSING[b.zone]) continue;
      const importing = v >= 0;
      const w = 2 + (Math.abs(v) / maxAbs) * 16;
      const coords = arrow(b.zone, importing, 0.55);
      const from = importing ? COUNTRY[b.zone] : "Hungary";
      const to = importing ? "Hungary" : COUNTRY[b.zone];
      series.push({
        type: "lines",
        coordinateSystem: "geo",
        name: b.zone,
        zlevel: 2,
        symbol: ["none", "arrow"],
        symbolSize: Math.max(14, w * 2.2),
        lineStyle: { color: zoneColor(t, b.zone), width: w, opacity: 0.95, cap: "round" },
        effect: reduced || Math.abs(v) < 20 ? { show: false } : { show: true, period: Math.max(1.2, 6 - (Math.abs(v) / maxAbs) * 4.5), trailLength: 0, symbol: "circle", symbolSize: Math.max(3, w * 0.45), color: t.surface },
        tooltip: { formatter: () => `${from} → ${to}<br/><b>${num(Math.abs(v))} MW</b><br/>${formatTs(ts)}` },
        data: [{ coords }],
      });
      // Label just beyond the neighbour-side end of the arrow, clear of the arrowhead and line.
      labels.push({
        name: `${importing ? b.zone : "HU"} → ${importing ? "HU" : b.zone}\n${num(Math.abs(v))} MW`,
        value: along(b.zone, -0.95),
        label: { position: "inside" },
      });
    }

    const nv = net[index];
    series.push({
      type: "scatter",
      coordinateSystem: "geo",
      zlevel: 3,
      symbolSize: 0,
      silent: true,
      label: {
        show: true,
        formatter: "{b}",
        align: "center",
        color: t.text,
        fontSize: 12,
        fontWeight: 600,
        lineHeight: 15,
        backgroundColor: t.surface,
        borderColor: t.grid,
        borderWidth: 1,
        borderRadius: 4,
        padding: [3, 6],
      },
      data: labels,
    } as echarts.SeriesOption);
    series.push({
      type: "scatter",
      coordinateSystem: "geo",
      zlevel: 3,
      symbolSize: 0,
      silent: true,
      label: { show: true, formatter: "{b}", color: t.text, fontSize: 13, fontWeight: 700, lineHeight: 17, align: "center" },
      data: [
        {
          name: nv === null || nv === undefined ? "Hungary" : `Hungary\n${nv >= 0 ? "net import" : "net export"} ${num(Math.abs(nv))} MW`,
          value: [19.45, 47.0],
        },
      ],
    });

    return {
      backgroundColor: "transparent",
      animation: false,
      textStyle: { fontFamily: '"Source Sans 3", system-ui, sans-serif' },
      tooltip: { trigger: "item", backgroundColor: t.surface, borderColor: t.grid, textStyle: { color: t.text, fontSize: 12 } },
      geo: {
        map: "cee",
        roam: false,
        boundingCoords: VIEW,
        layoutCenter: ["50%", "50%"],
        layoutSize: "118%",
        silent: true,
        itemStyle: { areaColor: land, borderColor: t.surface, borderWidth: 1.2 },
        label: { show: false },
        regions: Object.entries(COUNTRY).map(([code, name]) => ({ name, itemStyle: { areaColor: code === "HU" ? huLand : zoneLand } })),
      },
      series: [
        ...series,
        {
          // Country names at hand-placed points (region centroids of UA and RO fall outside the view).
          type: "scatter",
          coordinateSystem: "geo",
          zlevel: 1,
          symbolSize: 0,
          silent: true,
          label: { show: true, formatter: "{b}", color: t.text2, fontSize: 12 },
          data: Object.entries(NAME_AT).map(([code, xy]) => ({ name: COUNTRY[code], value: xy })),
        },
      ],
    };
  }, [ready, t, borders, net, index, timestamps, maxAbs, reduced]);

  if (!option) return <div className="empty" style={{ height }}>Loading map…</div>;
  return <EChart option={option} height={height} label="Map of physical power flows across Hungary's borders" />;
}
